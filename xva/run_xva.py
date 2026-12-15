"""CVA / DVA (non-performance risk) for the Bank's OTC derivatives, end to end.

  curves + credit curves (observed CDS or proxy) -> Monte Carlo (Hull-White rates, EURUSD)
  -> trade MtM on 4,000 paths x half-monthly grid -> netting sets -> CSA collateral
  -> EE / ENE / PFE -> CVA, DVA, CS01, standard errors -> shortcut-method comparison
  -> SQLite + SQL, Excel workbook with formula recomputation, figures, report

Run: python -m xva.run_xva
"""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from openpyxl import Workbook  # noqa: E402
from openpyxl.styles import Font, PatternFill  # noqa: E402
from openpyxl.utils import get_column_letter  # noqa: E402

from .credit import spread_curve  # noqa: E402
from .curves import bootstrap_hazard, bootstrap_ois  # noqa: E402
from .exposure import apply_csa, profiles, simulate, trade_mtm  # noqa: E402
from .xva import cva_from_profile, cva_standard_error, dva_from_profile, spread_discount_adjustment  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OWN = "Own credit (the Bank)"


def load(data: Path):
    q = pd.read_csv(data / "ois_quotes.csv")
    curves = {c: bootstrap_ois(dict(zip(g.maturity_years, g.par_rate))) for c, g in q.groupby("curve")}
    params = pd.read_csv(data / "model_params.csv").iloc[0].to_dict()
    cpty = pd.read_csv(data / "counterparties.csv").fillna({"csa_id": ""})
    csas = pd.read_csv(data / "csas.csv").set_index("csa_id")
    trades = pd.read_csv(data / "trades.csv")
    return curves, params, cpty, csas, trades


def credit_curves(cpty: pd.DataFrame, usd, bump_bp: float = 0.0):
    out = {}
    for e in cpty.to_dict("records"):
        spreads, source = spread_curve(e)
        spreads = {t: s + bump_bp / 1e4 for t, s in spreads.items()}
        out[e["name"]] = (spreads, source, bootstrap_hazard(spreads, usd, e["recovery"]), e["recovery"])
    return out


def run_xva(data: Path = ROOT / "data", reports: Path = ROOT / "reports", n_paths: int = 4000, seed: int = 2025):
    curves, params, cpty, csas, trades = load(data)
    usd, eur = curves["USD"], curves["EUR"]
    sim = simulate(usd, eur, params, float(trades.maturity_years.max()) + 0.25, n_paths, seed)
    credit = credit_curves(cpty, usd)
    credit_up = credit_curves(cpty, usd, bump_bp=1.0)
    own_spreads, _, hz_own, rec_own = credit[OWN]

    results, profile_rows, nets = [], [], {}
    for name, g in trades.groupby("counterparty", sort=False):
        spreads, source, hz, rec = credit[name]
        info = cpty.set_index("name").loc[name]
        csa = csas.loc[info.csa_id].to_dict() if info.csa_id else None
        recs = g.to_dict("records")
        V = np.zeros_like(sim.x)
        standalone = 0.0
        for tr in recs:
            v = trade_mtm(tr, sim)
            standalone += cva_from_profile(profiles(v, sim).ee_disc.values, sim.grid, hz, rec)
            V += v
        netted = profiles(V, sim)
        E = apply_csa(V, csa)
        prof = profiles(E, sim)
        nets[name] = prof
        cva_net = cva_from_profile(netted.ee_disc.values, sim.grid, hz, rec)
        cva = cva_from_profile(prof.ee_disc.values, sim.grid, hz, rec)
        dva = dva_from_profile(prof.ene_disc.values, sim.grid, hz_own, rec_own)
        cs01 = cva_from_profile(prof.ee_disc.values, sim.grid, credit_up[name][2], rec) - cva
        own_cs01 = dva_from_profile(prof.ene_disc.values, sim.grid, credit_up[OWN][2], rec_own) - dva
        shortcut = spread_discount_adjustment(recs, usd, eur, params["eurusd_spot"], spreads, own_spreads)
        one_year = prof.t <= 1.0
        results.append({
            "counterparty": name, "rating": info.rating, "credit_source": source,
            "spread_5y_bp": round(spreads[5.0] * 1e4, 1), "csa": info.csa_id or "None", "trades": len(recs),
            "mtm_usd": float(V[0].mean()), "epe_1y_usd": float(prof.ee[one_year].mean()),
            "peak_pfe_usd": float(prof.pfe_975.max()),
            "cva_standalone_usd": standalone, "cva_netted_usd": cva_net, "cva_usd": cva,
            "cva_se_usd": cva_standard_error(E, sim, hz, rec), "dva_usd": dva,
            "fair_value_adj_usd": dva - cva, "shortcut_adj_usd": shortcut,
            "cva_cs01_usd": cs01, "dva_cs01_usd": own_cs01,
        })
        q_c, q_o = hz.survival(prof.t.values), hz_own.survival(prof.t.values)
        profile_rows.append(prof.assign(counterparty=name, survival_cpty=q_c, survival_own=q_o))

    res = pd.DataFrame(results)
    prof_all = pd.concat(profile_rows, ignore_index=True)
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "figures").mkdir(exist_ok=True)
    res.to_csv(reports / "xva_results.csv", index=False)
    con = _db(data / "xva.db", cpty, csas, trades, prof_all, res)
    sql_out = [(n, pd.read_sql_query(s, con)) for n, s in _queries()]
    con.close()
    _workbook(reports / "xva_workbook.xlsx", res, prof_all, cpty)
    _figures(res, nets, reports / "figures")
    _report(res, sql_out, sim, params, reports)
    return res, prof_all, sim


# ---------------------------------------------------------------------------------------------
def _db(path: Path, cpty, csas, trades, prof, res) -> sqlite3.Connection:
    if path.exists():
        path.unlink()
    con = sqlite3.connect(path)
    con.executescript((ROOT / "sql" / "schema.sql").read_text())
    cpty.to_sql("counterparties", con, if_exists="append", index=False)
    csas.reset_index().to_sql("csas", con, if_exists="append", index=False)
    trades.to_sql("trades", con, if_exists="append", index=False)
    prof[["counterparty", "t", "ee_disc", "ene_disc", "ee", "ene", "pfe_975", "nfe_025", "survival_cpty", "survival_own"]
         ].to_sql("exposure_profiles", con, if_exists="append", index=False)
    res.to_sql("xva_results", con, if_exists="append", index=False)
    con.commit()
    return con


def _queries():
    text = (ROOT / "sql" / "xva_queries.sql").read_text()
    parts = re.split(r"^-- name:\s*(.+)$", text, flags=re.M)
    return [(parts[i].strip(), parts[i + 1].strip()) for i in range(1, len(parts), 2)]


def _workbook(path: Path, res: pd.DataFrame, prof: pd.DataFrame, cpty: pd.DataFrame) -> None:
    head, fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="2E2E38")
    usd_fmt = '#,##0;[Red](#,##0)'
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws["A1"] = "CVA / DVA recomputed in Excel from the simulated exposure profiles (sheet CVA_Calc)"
    ws["A1"].font = Font(bold=True, size=13)
    cols = ["Counterparty", "Credit source", "CSA", "MtM (USD)", "CVA Python", "CVA Excel", "Diff",
            "DVA Python", "DVA Excel", "Diff", "Fair value adj. (DVA - CVA)", "Shortcut method adj."]
    for j, c in enumerate(cols, 1):
        cell = ws.cell(row=3, column=j, value=c)
        cell.font, cell.fill = head, fill
    for i, r in enumerate(res.itertuples(), start=4):
        ws.append([r.counterparty, r.credit_source, r.csa, r.mtm_usd, r.cva_usd,
                   f'=SUMIF(CVA_Calc!$A:$A,A{i},CVA_Calc!$L:$L)', f"=F{i}-E{i}", r.dva_usd,
                   f'=SUMIF(CVA_Calc!$A:$A,A{i},CVA_Calc!$M:$M)', f"=I{i}-H{i}", f"=I{i}-F{i}", r.shortcut_adj_usd])
        for col in (4, 5, 6, 8, 9, 11, 12):
            ws.cell(row=i, column=col).number_format = usd_fmt
        for col in (7, 10):
            ws.cell(row=i, column=col).number_format = "0.0000"
    t = 4 + len(res)
    ws.cell(row=t, column=1, value="Total").font = Font(bold=True)
    for col in (4, 5, 6, 8, 9, 11, 12):
        L = get_column_letter(col)
        ws.cell(row=t, column=col, value=f"=SUM({L}4:{L}{t - 1})").number_format = usd_fmt
    for j, w in enumerate([24, 30, 8, 15, 13, 13, 9, 13, 13, 9, 18, 18], 1):
        ws.column_dimensions[get_column_letter(j)].width = w

    ws = wb.create_sheet("CVA_Calc")
    cols = ["Counterparty", "t (yrs)", "Disc. EE", "Disc. ENE", "Q cpty", "Q own", "LGD cpty", "LGD own",
            "PD cpty (bucket)", "PD own (bucket)", "EE mid", "CVA contribution", "DVA contribution"]
    for j, c in enumerate(cols, 1):
        cell = ws.cell(row=1, column=j, value=c)
        cell.font, cell.fill = head, fill
    rec = dict(zip(cpty.name, cpty.recovery))
    row = 2
    for name, g in prof.groupby("counterparty", sort=False):
        first = row
        for p in g.itertuples():
            r = row
            if r == first:
                ws.append([name, p.t, p.ee_disc, p.ene_disc, p.survival_cpty, p.survival_own,
                           1 - rec[name], 1 - rec[OWN], None, None, None, None, None])
            else:
                ws.append([name, p.t, p.ee_disc, p.ene_disc, p.survival_cpty, p.survival_own,
                           1 - rec[name], 1 - rec[OWN], f"=E{r - 1}-E{r}", f"=F{r - 1}-F{r}",
                           f"=0.5*(C{r - 1}+C{r})", f"=G{r}*K{r}*I{r}", f"=-H{r}*0.5*(D{r - 1}+D{r})*J{r}"])
            row += 1
    for j, w in enumerate([24, 8, 14, 14, 10, 10, 9, 9, 12, 12, 14, 14, 14], 1):
        ws.column_dimensions[get_column_letter(j)].width = w
    ws.freeze_panes = "B2"
    wb.save(path)


def _figures(res: pd.DataFrame, nets: dict, out: Path) -> None:
    fig, axes = plt.subplots(2, 3, figsize=(15, 8), sharex=True)
    for ax, (name, p) in zip(axes.ravel(), nets.items()):
        ax.fill_between(p.t, p.nfe_025 / 1e6, p.pfe_975 / 1e6, color="#AED6F1", alpha=0.6, label="2.5%-97.5% band")
        ax.plot(p.t, p.ee / 1e6, color="#C0392B", label="EE")
        ax.plot(p.t, p.ene / 1e6, color="#27AE60", label="ENE")
        ax.axhline(0, color="black", lw=0.6)
        ax.set_title(name, fontsize=10)
        ax.set_ylabel("USD m")
    axes[0, 0].legend(fontsize=8)
    for ax in axes[1]:
        ax.set_xlabel("years")
    fig.suptitle("Collateralised exposure profiles by netting set")
    fig.tight_layout()
    fig.savefig(out / "exposure_profiles.png", dpi=130)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(11, 5))
    x = np.arange(len(res))
    w = 0.27
    ax.bar(x - w, res.cva_standalone_usd / 1e3, w, label="No netting", color="#D5D8DC")
    ax.bar(x, res.cva_netted_usd / 1e3, w, label="Netting", color="#85929E")
    ax.bar(x + w, res.cva_usd / 1e3, w, label="Netting + CSA", color="#C0392B")
    ax.set_xticks(x, res.counterparty, rotation=15, fontsize=9)
    ax.set_ylabel("CVA (USD k)")
    ax.set_title("CVA: benefit of netting and collateral")
    ax.legend()
    fig.tight_layout()
    fig.savefig(out / "cva_netting_collateral.png", dpi=130)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(11, 5))
    ax.bar(x - 0.2, res.fair_value_adj_usd / 1e3, 0.4, label="Monte Carlo (DVA - CVA)", color="#2E86C1")
    ax.bar(x + 0.2, res.shortcut_adj_usd / 1e3, 0.4, label="Shortcut: spread-adjusted discounting", color="#F5B041")
    ax.axhline(0, color="black", lw=0.6)
    ax.set_xticks(x, res.counterparty, rotation=15, fontsize=9)
    ax.set_ylabel("Fair value adjustment (USD k)")
    ax.set_title("Full exposure simulation vs the shortcut method")
    ax.legend()
    fig.tight_layout()
    fig.savefig(out / "mc_vs_shortcut.png", dpi=130)
    plt.close(fig)


def _md(df: pd.DataFrame) -> str:
    def f(v):
        if isinstance(v, (float, np.floating)):
            return f"{v:,.0f}" if abs(v) >= 100 else f"{v:,.2f}"
        return str(v)
    return ("| " + " | ".join(df.columns) + " |\n|" + "---|" * len(df.columns) + "\n"
            + "\n".join("| " + " | ".join(f(v) for v in r) + " |" for r in df.itertuples(index=False)))


def _report(res: pd.DataFrame, sql_out, sim, params, out: Path) -> None:
    tot = res[["mtm_usd", "cva_standalone_usd", "cva_netted_usd", "cva_usd", "dva_usd", "fair_value_adj_usd",
               "shortcut_adj_usd", "cva_cs01_usd"]].sum()
    net_benefit = 1 - tot.cva_netted_usd / tot.cva_standalone_usd
    csa_benefit = 1 - tot.cva_usd / tot.cva_netted_usd
    show = res[["counterparty", "credit_source", "csa", "mtm_usd", "peak_pfe_usd", "cva_usd", "cva_se_usd", "dva_usd",
                "fair_value_adj_usd", "shortcut_adj_usd", "cva_cs01_usd"]].rename(columns={
        "credit_source": "credit curve", "mtm_usd": "MtM", "peak_pfe_usd": "peak PFE 97.5%", "cva_usd": "CVA",
        "cva_se_usd": "CVA std err", "dva_usd": "DVA", "fair_value_adj_usd": "FV adj (DVA-CVA)",
        "shortcut_adj_usd": "shortcut adj", "cva_cs01_usd": "CVA CS01"})
    lines = [
        "# Non-performance risk: CVA / DVA report", "",
        f"Valuation date 31-Dec-2025 · {len(res)} netting sets · {sim.n_paths:,} Monte Carlo paths (antithetic) · "
        f"{len(sim.grid) - 1} half-monthly time steps · Hull-White a = {params['hw_a']}, sigma = {params['hw_sigma'] * 1e4:.0f}bp · "
        f"EURUSD vol {params['eurusd_vol']:.0%}, rates-FX correlation {params['rho_rates_fx']}", "",
        "## Headline", "",
        f"- Net derivative fair value before credit adjustments: **USD {tot.mtm_usd:,.0f}**.",
        f"- CVA **USD {tot.cva_usd:,.0f}**, DVA **USD {tot.dva_usd:,.0f}**: net fair value adjustment "
        f"**USD {tot.fair_value_adj_usd:,.0f}**.",
        f"- Netting cuts CVA by **{net_benefit:.0%}** and CSAs cut the netted CVA by a further **{csa_benefit:.0%}** "
        f"(no netting USD {tot.cva_standalone_usd:,.0f} -> netting USD {tot.cva_netted_usd:,.0f} -> netting + CSA USD {tot.cva_usd:,.0f}).",
        f"- CVA CS01 (all counterparty spreads +1bp): **USD {tot.cva_cs01_usd:,.0f}**.",
        f"- The shortcut 'spread-adjusted discounting' method gives **USD {tot.shortcut_adj_usd:,.0f}** against "
        f"USD {tot.fair_value_adj_usd:,.0f} from the full simulation. The totals are close only because errors offset: "
        f"the gross netting-set error is **USD {(res.shortcut_adj_usd - res.fair_value_adj_usd).abs().sum():,.0f}**, because the "
        "shortcut ignores collateral and the potential exposure of near-the-money netting sets.",
        "", "## By netting set", _md(show), "",
        "## Method", "",
        "- **Exposure:** USD rates follow one-factor Hull-White fitted exactly to the SOFR OIS curve; EURUSD is lognormal "
        "around the curve-implied forward, correlated with rates. Every trade is revalued on every path and date "
        "(swaps with closed-form Hull-White bond prices; forwards from simulated spot and bond prices).",
        "- **Netting and collateral:** trades are summed within each ISDA netting set. Under a CSA, collateral at t is "
        "the value one margin period of risk earlier (10 business days) less the threshold and minimum transfer amount.",
        "- **Credit:** hazard rates are bootstrapped from CDS spreads (observed single-name where liquid, otherwise a "
        "rating x sector proxy curve); 40% recovery.",
        "- **CVA** = LGD x sum of discounted EE x marginal default probability of the counterparty; **DVA** is the mirror "
        "image on the negative exposure using the Bank's own credit. Both are unilateral.",
        "- **Standard error** from per-path CVA with antithetic pairs averaged.",
        "", "## SQL analytics (`sql/xva_queries.sql`)"]
    for name, df in sql_out:
        lines += ["", f"### {name}", _md(df)]
    lines += ["", "## Figures", "![profiles](figures/exposure_profiles.png)", "",
              "![netting](figures/cva_netting_collateral.png)", "", "![shortcut](figures/mc_vs_shortcut.png)", ""]
    (out / "xva_report.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    r, _, _ = run_xva()
    pd.set_option("display.width", 250)
    print(r.drop(columns=["credit_source"]).round(0).to_string())
