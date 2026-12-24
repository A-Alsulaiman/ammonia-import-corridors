"""Routed-distance sensitivity of the plant-to-port link.

Supplementary Information, Section S7.3 (Reviewer 1, comment 6).

The model measures the plant-to-port distance along the great circle and charges a
pipeline cost per tonne and kilometre. A routed link is longer, and over rugged
terrain it costs more per kilometre. This script multiplies every plant-to-port
distance by a routed-distance factor f and reports what follows for the levelised
cost, for normalised NPV and for the country rankings. The model is not re-run:

    extra levelised cost       = (f - 1) * c * d * (1 + m)
    largest fall in NPV, a run = phi * (f - 1) * c * d * (1 + m)
    smallest fall in NPV       = (1 - tax rate) * largest fall

with d the distance of the site drawn in the run, c the pipeline coefficient, m the
distribution and R&D markup on operating costs and phi the ratio of discounted to
undiscounted lifetime output (Section S7.2). Tax is charged on positive monthly net
revenue only, so a higher cost lowers the tax paid by between zero and the tax rate
times the extra cost; the two limits above bracket the fall in every run and therefore
the fall of the median.

The script also re-ranks the saved candidate sites of each country with the factor
applied to the distance term of the ranking score (10 L + kappa * f * d).
It also counts the selected sites that would lie beyond the distance cap of the siting
step if the factor were applied to the cap as well (the cap was kept on straight-line distance).

Input (read from the model folder)
-----
input_parameters.json                                              financial inputs, pipeline coefficient, markup
npv_effects_cost_structure_country_breakdown_eligible_only.csv     mean NPV effect of each cost component, per case
npv_ci_run_level_values_eligible_only.csv                          run-level NPV, 4,000 runs per case
trade_version_results/<country>/npv results/v14_DATASET_hourly_highgas.xlsx     sheet Locations: site drawn in each run
trade_version_results/<country>/optimal_locations/ammonia_delivered_costs.csv   candidate sites of the siting step
optional third argument: TableS7_2_unresolved_comparisons.csv of Section S7.1, to mark statistical ties

Output (written to the output folder, by default ``outputs`` next to this script)
------
TableS7_6_plant_to_port_link.csv             the link in the model, by country
TableS7_7_routed_distance_sensitivity.csv    sensitivity by country
TableS7_8_longest_links_by_ranking.csv       the four longest links in each ranking
routed_distance_by_case.csv                  all 58 cases, all factors, both limits
routed_distance_headline_numbers.txt         the numbers quoted in the text

Usage
-----
    python routed_distance_sensitivity.py path/to/AP_IRA_Model [output folder] [ties table]
"""
import json
import sys
from pathlib import Path

import numpy as np
import openpyxl
import pandas as pd

PATHS = ["gray", "blue", "green"]
LABEL = {"gray": "Grey", "blue": "Blue", "green": "Green"}
TECH = {"AP SMR": "gray", "AP CCS": "blue", "AP AEC": "green"}
YEARS = (2030, 2040)
MODEL_YEAR = {2027: 2030, 2040: 2040}      # start year in the workbooks -> year label of the results
OPERATING_MONTHS = 40 * 12                 # L in global_variables.py
FACTORS = [1.2, 1.4, 2.0, 3.0]
TABLE_FACTORS = [1.4, 2.0, 3.0]
WORKBOOK = "v14_DATASET_hourly_highgas.xlsx"
US = "United States of America"
US_TARGET_PORTS = ["Port Lavaca", "Corpus Christi", "Deer Park"]   # USA_PRECOMPUTED_TARGET_PORTS in the wrapper
KEY_COUNTRIES = ["Saudi Arabia", "Turkey", "Namibia", US]          # the four longest links
CAP_KM = 800.0                             # largest plant-to-port distance kept by the siting step (straight line)
CAP_KM_US = 2000.0                         # cap of the repeated screen for the United States (Section S7.4)
SHORT = {US: "United States"}
MINUS, DASH = "\u2212", "\u2013"


def fmt(v, d=1):
    return f"{v:,.{d}f}".replace("-", MINUS)


def sn(country):
    return SHORT.get(country, country)


def read_sheet(path, sheet):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    rows = wb[sheet].iter_rows(values_only=True)
    head = [str(h) for h in next(rows)]
    df = pd.DataFrame(list(rows), columns=head)
    wb.close()
    return df


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    model = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parent / "outputs"
    ties_path = Path(sys.argv[3]) if len(sys.argv) > 3 else None
    out.mkdir(parents=True, exist_ok=True)
    res = model / "trade_version_results"

    # ---- constants of the model
    fin = json.loads((model / "input_parameters.json").read_text(encoding="utf-8"))
    fi, mi = fin["financial_inputs"], fin["MI_OPEX_inputs"]
    tax = fi["federal_tax"] + fi["state_tax"]
    rate = fi["equity"] * fi["return_on_equity"] + (1 - fi["equity"]) * fi["cost_of_debt"] * (1 - tax)
    c, life = fi["construction_time"], OPERATING_MONTHS
    k = np.arange(c + 1, c + life + 1)
    phi = float(((1 + rate / 12) ** -k).sum() / life)
    markup = mi["distribution_and_marketing"] * (1 + mi["R&D costs"])
    coef = mi["to_port_pipeline_usd_per_tkm"]
    keep = 1 - tax
    unit = phi * (1 + markup) * coef       # largest fall in NPV per km and per unit of (f - 1)

    # ---- run-level NPV with the site drawn in each run
    raw = pd.read_csv(model / "npv_ci_run_level_values_eligible_only.csv", usecols=["country", "year", "simulation", "pathway_key", "npv"])
    loc = []
    for cname in sorted(raw.country.unique()):
        t = read_sheet(res / cname / "npv results" / WORKBOOK, "Locations")
        t["country"] = cname
        loc.append(t[["country", "time", "simulation", "city", "selected_port", "distance_km", "to_port_cost_usd_per_tnh3"]])
    loc = pd.concat(loc, ignore_index=True)
    loc["year"] = loc.time.map(MODEL_YEAR)
    runs = raw.merge(loc.drop(columns="time"), on=["country", "year", "simulation"], how="left", validate="many_to_one")
    if runs.distance_km.isna().any() or not np.allclose(runs.to_port_cost_usd_per_tnh3, coef * runs.distance_km):
        raise ValueError("run-level results and site draws do not reconcile")
    runs = runs.rename(columns={"pathway_key": "pathway"})
    runs["shift_unit"] = unit * runs.distance_km

    # ---- saved cost effects: check of phi on the to-port cost, and the full levelised cost
    eff = pd.read_csv(model / "npv_effects_cost_structure_country_breakdown_eligible_only.csv")
    eff = eff.assign(pathway=eff.technology.map(TECH), year=eff.display_year)
    tot = (-eff.groupby(["pathway", "year", "country"]).mean_effect_on_NPV.sum() / phi).rename("L_cost_total").reset_index()
    tp = eff[eff.parameter == "Transport to port"][["pathway", "year", "country", "mean_effect_on_NPV"]]

    # ---- sensitivity per case
    rows = []
    for (p, y, cname), s in runs.groupby(["pathway", "year", "country"]):
        r = {"pathway": p, "year": y, "country": cname, "median0": s.npv.median(), "mean0": s.npv.mean(), "mean_d": s.distance_km.mean(), "cost0": coef * s.distance_km.mean()}
        for f in FACTORS:
            r[f"dcost_{f}"] = (1 + markup) * (f - 1) * r["cost0"]
            r[f"med_lo_{f}"] = (s.npv - (f - 1) * s.shift_unit).median()              # median with the largest fall
            r[f"med_hi_{f}"] = (s.npv - keep * (f - 1) * s.shift_unit).median()       # median with the smallest fall
            r[f"dmed_max_{f}"] = r["median0"] - r[f"med_lo_{f}"]
            r[f"dmed_min_{f}"] = r["median0"] - r[f"med_hi_{f}"]
        rows.append(r)
    S = pd.DataFrame(rows).merge(tot, on=["pathway", "year", "country"], validate="one_to_one").merge(tp, on=["pathway", "year", "country"], validate="one_to_one")
    S["phi_check"] = S.mean_effect_on_NPV / (-phi * S.cost0)
    S["share_pct"] = 100 * S.cost0 / S.L_cost_total
    S["_o"] = S.pathway.map(PATHS.index)
    S = S.sort_values(["_o", "year", "median0"], ascending=[True, True, False]).drop(columns="_o").reset_index(drop=True)
    S["rank"] = S.groupby(["pathway", "year"]).median0.rank(ascending=False).astype(int)
    S["n"] = S.groupby(["pathway", "year"]).median0.transform("size")

    def ranking(p, y):
        return S[(S.pathway == p) & (S.year == y)].sort_values("median0", ascending=False).reset_index(drop=True)

    # ---- lowest factor at which a country could fall one place (factor on that country alone, no tax response)
    def breakeven(p, y, cname, target, hi=2000.0):
        s = runs[(runs.pathway == p) & (runs.year == y) & (runs.country == cname)]
        g = lambda f: (s.npv - (f - 1) * s.shift_unit).median() - target
        if g(hi) > 0:
            return np.inf
        a, b = 1.0, hi
        for _ in range(80):
            mid = 0.5 * (a + b)
            a, b = (mid, b) if g(mid) > 0 else (a, mid)
        return 0.5 * (a + b)

    nxt, gap, fb = {}, {}, {}
    for p in PATHS:
        for y in YEARS:
            s = ranking(p, y)
            for i in range(len(s) - 1):
                key = (p, y, s.loc[i, "country"])
                nxt[key], gap[key] = s.loc[i + 1, "country"], s.loc[i, "median0"] - s.loc[i + 1, "median0"]
                fb[key] = breakeven(p, y, s.loc[i, "country"], s.loc[i + 1, "median0"])
    keys = list(zip(S.pathway, S.year, S.country))
    S["next"] = [nxt.get(q, "") for q in keys]
    S["gap_next"] = [gap.get(q, np.nan) for q in keys]
    S["f_break"] = [fb.get(q, np.nan) for q in keys]

    # ---- every pair of countries within a ranking: can the order change?
    ties = set()
    if ties_path and ties_path.exists():
        t = pd.read_csv(ties_path)
        name = {"Countries, grey ammonia": "gray", "Countries, blue ammonia": "blue", "Countries, green ammonia": "green"}
        ties = {(name[r["Comparison"]], int(r["Year"]), frozenset([r["Higher median"], r["Lower median"]])) for _, r in t.iterrows() if r["Comparison"] in name}
    pairs = []
    for p in PATHS:
        for y in YEARS:
            s = ranking(p, y)
            for i in range(len(s)):
                for j in range(i + 1, len(s)):
                    a, b = s.loc[i], s.loc[j]
                    row = {"pathway": p, "year": y, "upper": sn(a.country), "lower": sn(b.country), "place": i + 1, "adjacent": j == i + 1, "gap": a.median0 - b.median0,
                           "tie": (p, y, frozenset([sn(a.country), sn(b.country)])) in ties}
                    for f in FACTORS:
                        row[f"can_change_{f}"] = not (a[f"med_lo_{f}"] > b[f"med_hi_{f}"])                     # for some tax response
                        row[f"changes_{f}"] = bool(a[f"med_lo_{f}"] < b[f"med_lo_{f}"] and a[f"med_hi_{f}"] < b[f"med_hi_{f}"])   # in both limits
                    pairs.append(row)
    P = pd.DataFrame(pairs)

    # ---- site selection with the factor in the ranking score
    cand, base, sel = {}, {}, []
    for cname in sorted(raw.country.unique()):
        cd = pd.read_csv(res / cname / "optimal_locations" / "ammonia_delivered_costs.csv")
        if cname == US:
            cd = cd[cd.nearest_port.isin(US_TARGET_PORTS)]
        cd = cd.assign(key=list(zip(cd.lat.round(3), cd.lon.round(3))))
        kappa = cd.pipeline_coeff_usd_per_tkm.iloc[0]
        top0 = cd.assign(z=10 * cd.lcoe_usd_per_mwh + kappa * cd.distance_km).nsmallest(10, "z")
        drawn = loc[loc.country == cname].drop_duplicates("city")
        if sorted(top0.distance_km.round(1)) != sorted(drawn.distance_km.round(1)):
            raise ValueError(f"the ten selected sites of {cname} are not reproduced from the candidate table")
        cand[cname], base[cname] = cd, top0
        rec = {"country": cname, "n_candidates": len(cd), "d_mean_base": top0.distance_km.mean(), "lcoe_mean_base": top0.lcoe_usd_per_mwh.mean()}
        for f in FACTORS:
            top = cd.assign(z=10 * cd.lcoe_usd_per_mwh + kappa * f * cd.distance_km).nsmallest(10, "z")
            rec[f"kept_{f}"] = len(set(top.key) & set(top0.key))
            rec[f"d_mean_{f}"] = top.distance_km.mean()
            rec[f"lcoe_mean_{f}"] = top.lcoe_usd_per_mwh.mean()
            rec[f"ports_{f}"] = "; ".join(f"{q} ({n})" for q, n in top.nearest_port.value_counts().items())
        sel.append(rec)
    SEL = pd.DataFrame(sel).set_index("country")

    # ---- per country
    A = S.groupby("country").agg(cost0=("cost0", "first"), mean_d=("mean_d", "first"), share_lo=("share_pct", "min"), share_hi=("share_pct", "max"),
                                 **{f"dcost_{f}": (f"dcost_{f}", "first") for f in FACTORS}, **{f"fall_{f}": (f"dmed_max_{f}", "max") for f in FACTORS})
    order = list(A.sort_values("cost0", ascending=False).index)

    # ---- Table S7.6
    t6 = []
    for cname in order:
        d = base[cname].distance_km
        lo, hi = fmt(A.loc[cname, "share_lo"], 2), fmt(A.loc[cname, "share_hi"], 2)
        t6.append({"Country": sn(cname), "Straight-line distance of the ten sites, median (range) (km)": f"{fmt(d.median())} ({fmt(d.min())} to {fmt(d.max())})",
                   "Mean distance over the runs (km)": fmt(A.loc[cname, "mean_d"]), "Plant-to-port cost (USD/tNH₃)": fmt(A.loc[cname, "cost0"], 2),
                   "NPV effect (USD/tNH₃)": fmt(-phi * A.loc[cname, "cost0"], 2), "Share of full levelised cost (%)": lo if lo == hi else f"{lo} to {hi}"})
    pd.DataFrame(t6).to_csv(out / "TableS7_6_plant_to_port_link.csv", index=False)

    # ---- Table S7.7
    t7 = []
    for cname in order:
        row = {"Country": sn(cname)}
        for f in TABLE_FACTORS:
            row[f"Extra levelised cost at {f} (USD/tNH₃)"] = fmt(A.loc[cname, f"dcost_{f}"], 1)
        for f in TABLE_FACTORS:
            row[f"Largest fall in median NPV at {f} (USD/tNH₃)"] = fmt(A.loc[cname, f"fall_{f}"], 2)
        for f in TABLE_FACTORS:
            row[f"Selected sites kept at {f} (of ten)"] = int(SEL.loc[cname, f"kept_{f}"])
        t7.append(row)
    pd.DataFrame(t7).to_csv(out / "TableS7_7_routed_distance_sensitivity.csv", index=False)

    # ---- Table S7.8
    t8 = []
    for p in PATHS:
        for y in YEARS:
            for _, r in ranking(p, y).iterrows():
                if r["country"] not in KEY_COUNTRIES:
                    continue
                last = r["next"] == ""
                t8.append({"Pathway and year": f"{LABEL[p]}, {y}", "Country": sn(r["country"]), "Place": f"{int(r['rank'])} of {int(r['n'])}", "Median NPV (USD/tNH₃)": fmt(r["median0"], 2),
                           "Largest fall at 2.0 (USD/tNH₃)": fmt(r["dmed_max_2.0"], 2), "Next country": DASH if last else sn(r["next"]),
                           "Gap to next (USD/tNH₃)": DASH if last else fmt(r["gap_next"], 2), "Lowest factor at which the place could be lost": DASH if last else fmt(r["f_break"], 2)})
    pd.DataFrame(t8).to_csv(out / "TableS7_8_longest_links_by_ranking.csv", index=False)

    keepc = (["pathway", "year", "country", "rank", "n", "median0", "mean0", "mean_d", "cost0", "L_cost_total", "share_pct", "phi_check"]
             + [f"{q}_{f}" for f in FACTORS for q in ("dcost", "med_lo", "med_hi", "dmed_max", "dmed_min")] + ["next", "gap_next", "f_break"])
    S.assign(pathway=S.pathway.map(LABEL), country=S.country.map(sn), next=S.next.map(sn))[keepc].to_csv(out / "routed_distance_by_case.csv", index=False, float_format="%.4f")

    # ---- numbers quoted in the text
    L = []
    L.append(f"Pipeline coefficient {coef} USD/tNH3/km; phi {phi:.5f}; markup {100 * markup:.3f}%; tax rate {100 * tax:.2f}%; smallest fall as a share of the largest {100 * keep:.2f}%")
    L.append(f"Check of phi on the to-port cost (saved mean effect / (phi x mean drawn cost)), 58 cases: {S.phi_check.min():.5f} to {S.phi_check.max():.5f}")
    L.append(f"Per 100 km of extra routed distance: levelised cost +{100 * coef * (1 + markup):.3f} USD/tNH3 with the markup; NPV falls by {100 * unit * keep:.4f} to {100 * unit:.4f} USD/tNH3")
    L.append(f"Plant-to-port cost, mean over the runs: {A.cost0.min():.3f} ({sn(A.cost0.idxmin())}) to {A.cost0.max():.3f} ({sn(A.cost0.idxmax())}) USD/tNH3")
    L.append(f"Share of the full levelised cost over the 58 cases: {S.share_pct.min():.3f}% to {S.share_pct.max():.3f}%; countries with a case above 1%: {sorted({sn(q) for q in S[S.share_pct > 1].country})}")
    for cname in ("Saudi Arabia", "Turkey"):
        for port, grp in base[cname].groupby("nearest_port"):
            L.append(f"{cname}: {len(grp)} of the ten sites linked to {port}, straight-line distance {grp.distance_km.min():.1f} to {grp.distance_km.max():.1f} km")
        s = S[S.country == cname]
        L.append(f"{cname}: mean distance over the runs {A.loc[cname, 'mean_d']:.1f} km; cost {A.loc[cname, 'cost0']:.3f} USD/tNH3; share of full levelised cost {s.share_pct.min():.2f}% to {s.share_pct.max():.2f}%")
        for f in FACTORS:
            L.append(f"{cname}, factor {f}: extra levelised cost {A.loc[cname, f'dcost_{f}']:.3f}; fall in median NPV, largest case {s[f'dmed_max_{f}'].max():.3f} (range of the pre-tax fall over its cases {s[f'dmed_max_{f}'].min():.3f} to {s[f'dmed_max_{f}'].max():.3f}; "
                     f"with the full tax response {s[f'dmed_min_{f}'].min():.3f} to {s[f'dmed_min_{f}'].max():.3f}); as a share of the absolute median NPV at most {100 * (s[f'dmed_max_{f}'] / s.median0.abs()).max():.1f}%")
        b = S[(S.country == cname) & S.f_break.notna()].sort_values("f_break")
        L.append(f"{cname}: lowest factor at which a place could be lost: " + "; ".join(f"{LABEL[r.pathway]} {r.year} {r.f_break:.2f} (next {sn(r.next)}, {r.gap_next:.2f} behind)" for r in b.itertuples()))
    for f in FACTORS:
        rel = S[f"dmed_max_{f}"] / S.median0.abs()
        i = rel.idxmax()
        L.append(f"Factor {f}: largest fall in median NPV over the 58 cases {S[f'dmed_max_{f}'].max():.3f} USD/tNH3 ({sn(S.loc[S[f'dmed_max_{f}'].idxmax(), 'country'])}); "
                 f"at most {100 * rel.max():.1f}% of the absolute median NPV ({LABEL[S.loc[i, 'pathway']]} {S.loc[i, 'year']} {sn(S.loc[i, 'country'])})")
        ch, can = P[P[f"changes_{f}"]], P[P[f"can_change_{f}"]]
        L.append(f"Factor {f} on every country: of {len(P)} country pairs, {len(ch)} change order in both limits of the tax response and {len(can)} could change; rankings changed {ch.groupby(['pathway', 'year']).ngroups} of 6; "
                 f"non-adjacent pairs among them {int((~can.adjacent).sum())}; largest gap among them {can.gap.max():.2f}")
        L.append("   " + "; ".join(f"{LABEL[r['pathway']]} {r['year']} {r['upper']}/{r['lower']} (places {r['place']} and {r['place'] + 1}, {r['gap']:.2f} apart{', statistical tie' if r['tie'] else ''}"
                                   f"{'' if r[f'changes_{f}'] else ', only for some tax responses'})" for _, r in can.iterrows()))
    low = S[S.f_break <= 2].sort_values("f_break")
    L.append(f"Cases with a next-ranked country: {int(S.f_break.notna().sum())}; a place could be lost at a factor of 2.0 or less in {len(low)}, where the next country is at most {low.gap_next.max():.2f} USD/tNH3 behind: "
             + "; ".join(f"{LABEL[r.pathway]} {r.year} {sn(r.country)} {r.f_break:.2f}" for r in low.itertuples()))
    for f in TABLE_FACTORS:
        kk = SEL[f"kept_{f}"]
        L.append(f"Sites kept with the factor {f} in the ranking score: " + "; ".join(f"{sn(q)} {int(v)}" for q, v in kk.items()))
    for cname in ("Turkey", "Saudi Arabia", "Oman"):
        L.append(f"{cname}: candidates {int(SEL.loc[cname, 'n_candidates'])}; mean distance of the selected ten {SEL.loc[cname, 'd_mean_base']:.1f} km, " + ", ".join(f"{SEL.loc[cname, f'd_mean_{f}']:.1f} at {f}" for f in TABLE_FACTORS)
                 + f"; mean LCOE {SEL.loc[cname, 'lcoe_mean_base']:.2f} USD/MWh, " + ", ".join(f"{SEL.loc[cname, f'lcoe_mean_{f}']:.2f} at {f}" for f in TABLE_FACTORS) + f"; ports at 2.0: {SEL.loc[cname, 'ports_2.0']}")
    L.append(f"Candidates of the United States (linked to the three Gulf Coast target ports): {int(SEL.loc[US, 'n_candidates'])}")
    # ---- sites beyond the distance cap of the siting step if the factor were applied to the cap as well
    cap = {q: (CAP_KM_US if q == US else CAP_KM) for q in base}
    for f in FACTORS:
        n = {q: int((f * base[q].distance_km > cap[q]).sum()) for q in sorted(base)}
        hit = "; ".join(f"{sn(q)} {v} of {len(base[q])}" for q, v in n.items() if v) or "none"
        L.append(f"Sites beyond the distance cap ({CAP_KM:.0f} km; United States {CAP_KM_US:.0f} km) with the factor {f} applied to the cap: {hit}")
    d = base["Namibia"].distance_km
    L.append(f"Namibia: straight-line distance of the ten sites {d.min():.1f} to {d.max():.1f} km; the first site reaches the cap at a factor of {CAP_KM / d.max():.2f} and the last at {CAP_KM / d.min():.2f}")
    (out / "routed_distance_headline_numbers.txt").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
