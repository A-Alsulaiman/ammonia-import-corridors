"""Normalised NPV and the levelised cost of ammonia.

Supplementary Information, Section S7.2 (Reviewer 1, comment 3).

Normalised NPV is the discounted cash flow of a plant divided by its undiscounted
lifetime output D. With Q the discounted output, R the levelised revenue and LCOA
the levelised cost (discounted cash outflows divided by Q):

    NPV = phi * (R - LCOA),    phi = Q / D

phi is the mean of the monthly discount factors over the operating months. This
script computes phi from the model inputs, converts the saved NPV effects of each
cost component into levelised costs and writes the tables of Section S7.2.

Input (read from the model folder)
-----
npv_effects_cost_structure_country_breakdown_eligible_only.csv   mean NPV effect of each cost component, per case
npv_ci_run_level_values_eligible_only.csv                        run-level NPV and carbon intensity, 4,000 runs per case
input_parameters.json                                            financial inputs (discount rate, construction time)
trade_version_results/Egypt/npv results/site_logistics_and_shipping.xlsx   optional, for the check of phi on a known cost

Output (written to the output folder, by default ``outputs`` next to this script)
------
TableS7_4_levelised_cost_summary.csv      levelised cost by pathway and year
TableS7_5_levelised_cost_by_case.csv      NPV and levelised cost for each case
levelised_cost_headline_numbers.txt       the numbers quoted in the text

Usage
-----
    python npv_and_levelised_cost.py path/to/AP_IRA_Model [output folder]
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

PATHS = ["gray", "blue", "green"]
LABEL = {"gray": "Grey", "blue": "Blue", "green": "Green"}
TECH = {"AP SMR": "gray", "AP CCS": "blue", "AP AEC": "green"}
YEARS = (2030, 2040)
OPERATING_MONTHS = 40 * 12  # L in global_variables.py
THRESHOLD = 3.38  # kgCO2e/kgH2-eq
SHORT = {"United States of America": "United States"}
MINUS = "\u2212"
GROUP = {
    "CAPEX": "production", "Financing": "production", "Plant-based OPEX": "production", "Wind and solar O&M": "production",
    "Battery fixed O&M": "production", "Battery variable O&M": "production", "Distribution and R&D markup": "production",
    "Feedstock price": "production", "CCS transport and storage": "production",
    "Transport to port": "logistics", "Shipping cost": "logistics",
    "Process carbon price": "carbon", "Embedded natural-gas carbon cost": "carbon", "Shipping carbon cost": "carbon",
    "Tax": "tax",
}


def f(v, d=0):
    return f"{v:,.{d}f}".replace("-", MINUS)


def rg(s, d=0):
    return f"{f(s.min(), d)} to {f(s.max(), d)}"


def cn(country):
    return SHORT.get(country, country)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    model = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parent / "outputs"
    out.mkdir(parents=True, exist_ok=True)

    # ---- phi from the model's financial inputs
    fin = json.loads((model / "input_parameters.json").read_text(encoding="utf-8"))
    fi, plant = fin["financial_inputs"], fin["engineering_inputs"]
    tax_rate = fi["federal_tax"] + fi["state_tax"]
    rate = fi["equity"] * fi["return_on_equity"] + (1 - fi["equity"]) * fi["cost_of_debt"] * (1 - tax_rate)
    df = 1 + rate / 12
    c, life = fi["construction_time"], OPERATING_MONTHS
    k = np.arange(c + 1, c + life + 1)  # operating months, counted from the start of construction
    phi = float((df ** -k).sum() / life)
    output_mt = plant["NH3"] * 365 * (life / 12) * fi["availability"] / 1e6

    # ---- cost effects per case, in levelised terms
    eff = pd.read_csv(model / "npv_effects_cost_structure_country_breakdown_eligible_only.csv")
    unknown = set(eff.parameter) - set(GROUP)
    if unknown:
        raise ValueError(f"components without a group: {sorted(unknown)}")
    eff = eff.assign(pathway=eff.technology.map(TECH), year=eff.display_year, grp=eff.parameter.map(GROUP))
    w = (-eff.pivot_table(index=["pathway", "year", "country"], columns="grp", values="mean_effect_on_NPV", aggfunc="sum")).reset_index()
    raw = pd.read_csv(model / "npv_ci_run_level_values_eligible_only.csv", usecols=["country", "year", "pathway_key", "npv", "total_ci_kgco2_per_kgh2eq"])
    runs = raw.groupby(["pathway_key", "year", "country"]).agg(mean_npv=("npv", "mean"), median_npv=("npv", "median"), ci_median=("total_ci_kgco2_per_kgh2eq", "median")).reset_index()
    w = w.merge(runs.rename(columns={"pathway_key": "pathway"}), on=["pathway", "year", "country"], validate="one_to_one")
    w["cost_total"] = w[["production", "logistics", "carbon", "tax"]].sum(axis=1)
    w["revenue"] = w.mean_npv + w.cost_total  # NPV = revenue - costs, means over the runs
    for col in ("production", "logistics", "carbon", "tax", "cost_total", "revenue", "mean_npv", "median_npv"):
        w["L_" + col] = w[col] / phi
    w["_o"] = w.pathway.map(PATHS.index)
    w = w.sort_values(["_o", "year", "median_npv"], ascending=[True, True, False]).drop(columns="_o").reset_index(drop=True)

    def sel(p, y):
        return w[(w.pathway == p) & (w.year == y)]

    # ---- Table S7.4
    head4 = ["Pathway and year", "Production at plant gate", "Transport to port and shipping", "Carbon costs", "Tax", "Full levelised cost", "Levelised revenue", "Levelised margin"]
    t4 = []
    for p in PATHS:
        for y in YEARS:
            s = sel(p, y)
            cell = lambda col: f"{f(s[col].mean())} ({rg(s[col])})"
            t4.append([f"{LABEL[p]}, {y}", cell("L_production"), cell("L_logistics"), cell("L_carbon"), cell("L_tax"), cell("L_cost_total"),
                       f(s.L_revenue.mean()), f"{f(s.L_mean_npv.mean())} ({f(s.L_mean_npv.max())} to {f(s.L_mean_npv.min())})"])
    pd.DataFrame(t4, columns=head4).to_csv(out / "TableS7_4_levelised_cost_summary.csv", index=False)

    # ---- Table S7.5
    keep = ["pathway", "year", "country", "median_npv", "mean_npv", "production", "logistics", "carbon", "tax", "cost_total", "revenue",
            "L_production", "L_logistics", "L_carbon", "L_tax", "L_cost_total", "L_revenue", "L_mean_npv", "L_median_npv"]
    w.assign(pathway=w.pathway.map(LABEL), country=w.country.map(cn))[keep].to_csv(out / "TableS7_5_levelised_cost_by_case.csv", index=False, float_format="%.4f")

    # ---- numbers quoted in the text
    gap = {}
    for y in YEARS:
        s = w[(w.year == y) & (w.ci_median < THRESHOLD)]
        gap[y] = -s.loc[s.groupby("country").median_npv.idxmax()].median_npv.median()
    eg = sel("green", 2030)
    eg = eg[eg.country == "Egypt"].iloc[0]
    same_mean = all(list(sel(p, y).sort_values("mean_npv", ascending=False).country) == list(sel(p, y).sort_values("L_cost_total").country) for p in PATHS for y in YEARS)
    swaps = []
    for p in PATHS:
        for y in YEARS:
            s = sel(p, y)
            a, b = list(s.sort_values("median_npv", ascending=False).country), list(s.sort_values("L_cost_total").country)
            pair = sorted({cn(u) for u, v in zip(a, b) if u != v})
            if pair:
                swaps.append(f"{LABEL[p]} {y}: {' and '.join(pair)}")
    dm = w.mean_npv - w.median_npv
    lines = [
        f"discount rate: {100 * rate:.4f} % a year ({100 * fi['equity']:.2f} % equity at {100 * fi['return_on_equity']:.2f} %, debt at {100 * fi['cost_of_debt']:.2f} % before tax at {100 * tax_rate:.2f} %)",
        f"construction {c} months, operation {life} months, availability {fi['availability']}; lifetime output {output_mt:.2f} Mt for {plant['NH3']:,} t/day",
        f"phi = {phi:.5f}; 1/phi = {1 / phi:.3f}",
        "levelised revenue (USD/tNH3): " + "; ".join(f"{y}: {rg(w[w.year == y].L_revenue)}, mean {f(w[w.year == y].L_revenue.mean())}" for y in YEARS),
    ]
    for label, col in (("production at plant gate", "L_production"), ("carbon costs", "L_carbon"), ("tax", "L_tax"), ("full levelised cost", "L_cost_total")):
        lines.append(f"{label} (USD/tNH3): " + "; ".join(f"{LABEL[p]} {y}: {rg(sel(p, y)[col])}" for p in PATHS for y in YEARS))
    lines += [
        f"transport to port and shipping (USD/tNH3): {rg(w.L_logistics)}; largest carbon cost of green ammonia: {f(w[w.pathway == 'green'].L_carbon.max())}",
        f"order by mean NPV equals order by full levelised cost in all six rankings: {same_mean}",
        "rankings where the order by median NPV differs from the order by cost: " + ("; ".join(swaps) if swaps else "none"),
        f"mean minus median NPV: {dm.min():.1f} to {dm.max():.1f} USD/tNH3",
        f"Egypt, green, 2030: median NPV {f(eg.median_npv, 2)} -> levelised {f(eg.median_npv / phi, 1)}; mean NPV {f(eg.mean_npv, 2)}; full levelised cost {f(eg.L_cost_total, 1)}",
        "median support gap of the best compliant pathway across the 13 countries: " + "; ".join(f"{y}: {gap[y]:.2f} -> levelised {gap[y] / phi:.1f}" for y in YEARS),
    ]
    site_file = model / "trade_version_results" / "Egypt" / "npv results" / "site_logistics_and_shipping.xlsx"
    if site_file.exists():
        cost = pd.read_excel(site_file).shipping_cost_usd_per_tnh3.mean()
        effect = eff[(eff.country == "Egypt") & (eff.parameter == "Shipping cost") & (eff.year == 2030)].mean_effect_on_NPV.iloc[0]
        lines.append(f"check of phi: Egypt shipping cost {cost:.2f} USD/tNH3 (mean of the sites), NPV effect {f(effect, 2)}, ratio {-effect / cost:.4f}")
    (out / "levelised_cost_headline_numbers.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\nwritten to {out}")


if __name__ == "__main__":
    main()
