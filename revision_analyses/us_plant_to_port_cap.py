"""The plant-to-port cap in the United States case.

Supplementary Information, Section S7.4 (Reviewer 1, comment 5).

The siting step keeps the 60 best-ranked cells of a country and discards those more
than 800 km from the nearest export port. For the United States this screen returns
no location, so the modelled case uses a wider shortlist, a 2,000 km cap and the cells
whose nearest port is one of three Gulf Coast ports. This script reports what the
screen returns under both caps and what the United States results would be with the
800 km cap. The model is not re-run.

Location screen: read from the saved candidate table of the wider screen.

NPV with the 800 km cap: for each of the 4,000 saved runs of a case, the three
logistics inputs of the site drawn in that run (distance to port, shipping cost and
shipping emissions) are replaced by those of the cell of the same rank in the 800 km
selection:

    change in NPV before tax = -(1 + m) * [ phi * (c * dd + ds) + psi_y * de ]

with dd, ds and de the changes in distance (km), shipping cost (USD/tNH3) and shipping
emissions (tCO2/tNH3), c the pipeline coefficient, m the distribution and R&D markup,
phi the ratio of discounted to undiscounted output (Section S7.2) and psi_y the saved
NPV effect of the shipping carbon cost per tCO2/tNH3 for start year y. Tax is charged
on positive monthly net revenue only, so the change after tax lies between 73.75% and
100% of this value (Section S7.3). For grey ammonia the three inputs are the only ones
that depend on the site. For blue and green ammonia the on-site renewable supply also
depends on the site and is left as in the modelled cells.

Two further cases keep the modelled sites and change the charged length of the inland
link only: at most 800 km, and no link at all.

Input (read from the model folder)
-----
input_parameters.json
npv_effects_cost_structure_country_breakdown_eligible_only.csv
npv_ci_run_level_values_eligible_only.csv
trade_version_results/United States of America/optimal_locations/ammonia_delivered_costs.csv   wider screen, 480 cells
trade_version_results/United States of America/npv results/site_logistics_and_shipping.xlsx    the ten modelled sites
trade_version_results/United States of America/npv results/v14_DATASET_hourly_highgas.xlsx     sheet Locations: site drawn in each run
trade_version_results/United States of America/<port>/shipping_route_<port>_Rotterdam_summary.csv   for the five ports
optional third argument: the output table of the standard screen (60 cells, 800 km), to report its number of rows

Output (written to the output folder, by default ``outputs`` next to this script)
------
TableS7_9_us_location_screen.csv     the location screen under both caps
TableS7_10_us_npv_both_caps.csv      median NPV of the United States under both caps
us_cap_headline_numbers.txt          the numbers quoted in the text

Usage
-----
    python us_plant_to_port_cap.py path/to/AP_IRA_Model [output folder] [standard screen table]
"""
import json
import sys
from pathlib import Path

import numpy as np
import openpyxl
import pandas as pd

PATHS = ["gray", "blue", "green"]
LABEL = {"gray": "Grey", "blue": "Blue", "green": "Green"}
YEARS = (2030, 2040)
MODEL_YEAR = {2027: 2030, 2040: 2040}
OPERATING_MONTHS = 40 * 12
US = "United States of America"
GULF = ["Port Lavaca", "Corpus Christi", "Deer Park"]        # USA_PRECOMPUTED_TARGET_PORTS in the wrapper
PACIFIC = ["San Diego", "Newport Beach", "Morro Bay"]
CAP_KM = 800.0
EUR_USD = 1.0821                                             # EUR_TO_USD_RATE_FOR_SHIPPING in the wrapper
CARGO_T = 50000.0
THRESHOLD = 3.38                                             # kgCO2e/kgH2-eq
MINUS, DASH = "\u2212", "\u2013"
N800, NALL, NGULF = "800 km cap, all ports", "2,000 km cap, all ports", "2,000 km cap, Gulf Coast ports (modelled case)"
NLIM, NNONE = "Gulf Coast ports, link charged for 800 km at most", "Gulf Coast ports, no inland link"


def fmt(v, d=1):
    return f"{v:,.{d}f}".replace("-", MINUS)


def rng(a, b, d=1):
    return f"{fmt(a, d)} to {fmt(b, d)}"


def read_sheet(path, sheet):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    rows = wb[sheet].iter_rows(values_only=True)
    head = [str(h) for h in next(rows)]
    df = pd.DataFrame(list(rows), columns=head)
    wb.close()
    return df


def shipping(folder, port, year):
    """Cost (USD/tNH3), emissions (tCO2/tNH3) and distance (km) as the input preparation reads them."""
    df = pd.read_csv(folder / port / f"shipping_route_{port.replace(' ', '_')}_Rotterdam_summary.csv")
    r = df[(df.year == year) & (df.decarbonisation_scenario == "bau")]
    r = r.loc[r.cost_eur_per_t_mid.idxmin()]
    return float(r.cost_eur_per_t_mid) * EUR_USD, float(r.total_co2_t_mid) / CARGO_T, float(r.distance_km)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    model = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parent / "outputs"
    std_path = Path(sys.argv[3]) if len(sys.argv) > 3 else None
    out.mkdir(parents=True, exist_ok=True)
    usdir = model / "trade_version_results" / US

    # ---- constants of the model
    fin = json.loads((model / "input_parameters.json").read_text(encoding="utf-8"))
    fi, mi = fin["financial_inputs"], fin["MI_OPEX_inputs"]
    tax = fi["federal_tax"] + fi["state_tax"]
    keep = 1 - tax
    rate = fi["equity"] * fi["return_on_equity"] + (1 - fi["equity"]) * fi["cost_of_debt"] * (1 - tax)
    c, life = fi["construction_time"], OPERATING_MONTHS
    k = np.arange(c + 1, c + life + 1)
    phi = float(((1 + rate / 12) ** -k).sum() / life)
    markup = mi["distribution_and_marketing"] * (1 + mi["R&D costs"])
    coef = mi["to_port_pipeline_usd_per_tkm"]

    # ---- location screen
    us = pd.read_csv(usdir / "optimal_locations" / "ammonia_delivered_costs.csv")
    us["z"] = us.nh3_delivered_usd_per_t
    t800 = us[us.distance_km <= CAP_KM].nsmallest(10, "z").reset_index(drop=True)
    tall = us.nsmallest(10, "z").reset_index(drop=True)
    tgulf = us[us.nearest_port.isin(GULF)].nsmallest(10, "z").reset_index(drop=True)
    st = pd.read_excel(usdir / "npv results" / "site_logistics_and_shipping.xlsx")
    if not (np.allclose(tgulf.distance_km.values, st.distance_km.values) and list(tgulf.nearest_port) == list(st.selected_port)):
        raise ValueError("the ten modelled sites are not reproduced from the candidate table")
    ship = {(p, y): shipping(usdir, p, y) for p in PACIFIC + ["Port Lavaca", "Corpus Christi"] for y in YEARS}
    cost30 = {p: ship[(p, 2030)][0] for p in PACIFIC + ["Port Lavaca", "Corpus Christi"]}     # the cash-flow model uses the 2030 row for both start years
    co230 = {p: ship[(p, 2030)][1] for p in cost30}
    sea = {p: ship[(p, 2030)][2] for p in cost30}
    std_rows = None
    if std_path and std_path.exists():
        std_rows = len(pd.read_csv(std_path))

    def screen(top, eligible):
        return {"eligible": eligible, "ports": "; ".join(f"{p} ({n})" for p, n in top.nearest_port.value_counts().items()), "lcoe": top.lcoe_usd_per_mwh, "d": top.distance_km, "z": top.z,
                "sea": top.nearest_port.map(sea), "ship": top.nearest_port.map(cost30), "co2": top.nearest_port.map(co230)}

    SC = {N800: screen(t800, int((us.distance_km <= CAP_KM).sum())), NALL: screen(tall, len(us)), NGULF: screen(tgulf, int(us.nearest_port.isin(GULF).sum()))}

    def t9_row(label, s):
        sea_txt = fmt(s["sea"].min(), 0) if round(s["sea"].min()) == round(s["sea"].max()) else rng(s["sea"].min(), s["sea"].max(), 0)
        ship_txt = fmt(s["ship"].min(), 1) if round(s["ship"].min(), 1) == round(s["ship"].max(), 1) else rng(s["ship"].min(), s["ship"].max(), 1)
        return [label, f"{s['eligible']:,}", s["ports"], fmt(s["lcoe"].median(), 1), f"{fmt(s['d'].median(), 1)} ({rng(s['d'].min(), s['d'].max(), 1)})", fmt(s["z"].median(), 1), sea_txt, ship_txt]

    head9 = ["Indicator", "Eligible cells", "Export ports of the ten selected cells", "Median LCOE proxy (USD/MWh)", "Distance to port: median (range) (km)", "Median proxy delivered cost (USD/tNH₃)",
             "Sea route to Rotterdam (km)", "Shipping cost (USD/tNH₃)"]
    t9 = [["60 cells, 800 km cap, all ports (standard screen)", "0", DASH, DASH, DASH, DASH, DASH, DASH],
          t9_row("Wider shortlist, 800 km cap, all ports", SC[N800]), t9_row("Wider shortlist, 2,000 km cap, all ports", SC[NALL]),
          t9_row("Wider shortlist, 2,000 km cap, Gulf Coast ports (modelled case)", SC[NGULF])]
    # one column per screen, one row per indicator
    pd.DataFrame(t9, columns=head9).set_index("Indicator").T.rename_axis("Indicator").reset_index().to_csv(out / "TableS7_9_us_location_screen.csv", index=False)

    # ---- saved runs of the United States with the site drawn in each run
    raw = pd.read_csv(model / "npv_ci_run_level_values_eligible_only.csv")
    med = raw.groupby(["pathway_key", "year", "country"]).npv.median().rename("median0").reset_index()
    loc = read_sheet(usdir / "npv results" / "v14_DATASET_hourly_highgas.xlsx", "Locations")
    loc["year"] = loc.time.map(MODEL_YEAR)
    r = raw[raw.country == US].merge(loc[["year", "simulation", "city", "distance_km", "shipping_cost_usd_per_tnh3", "shipping_co2_t_per_tnh3"]], on=["year", "simulation"], validate="many_to_one")
    r["k"] = r.city.map({ch: i for i, ch in enumerate("ABCDEFGHIJ")})
    if r.k.isna().any() or not np.allclose(r.distance_km, r.k.map(dict(enumerate(st.distance_km.round(1)))), atol=0.051):
        raise ValueError("site draws do not match the ten modelled sites")

    # ---- NPV effect of the shipping carbon cost per tCO2/tNH3, from the saved effects
    eff = pd.read_csv(model / "npv_effects_cost_structure_country_breakdown_eligible_only.csv")
    e = eff[(eff.country == US) & (eff.parameter == "Shipping carbon cost")]
    psi = {y: float(-e[e.display_year == y].mean_effect_on_NPV.iloc[0] / r.shipping_co2_t_per_tnh3.iloc[0]) for y in YEARS}

    def variant(top=None, charged_km=None):
        if top is None:      # the modelled sites with the inland link charged for at most `charged_km`
            dd, ds, de = np.minimum(r.distance_km, charged_km) - r.distance_km, 0.0 * r.distance_km, 0.0 * r.distance_km
        else:
            dd = r.k.map(dict(enumerate(top.distance_km))) - r.distance_km
            ds = r.k.map(dict(enumerate(top.nearest_port.map(cost30)))) - r.shipping_cost_usd_per_tnh3
            de = r.k.map(dict(enumerate(top.nearest_port.map(co230)))) - r.shipping_co2_t_per_tnh3
        pre = -(1 + markup) * (phi * (coef * dd + ds) + r.year.map(psi) * de)
        v = r.assign(dport=coef * dd, dship=ds, dcarbon=r.year.map(psi) * de / phi, npv_lo=r.npv + np.minimum(pre, keep * pre), npv_hi=r.npv + np.maximum(pre, keep * pre))
        rows = []
        for (p, y), s in v.groupby(["pathway_key", "year"]):
            others = med[(med.pathway_key == p) & (med.year == y) & (med.country != US)].median0.values
            place = lambda val: int((others > val).sum()) + 1
            m0, lo, hi = float(s.npv.median()), float(s.npv_lo.median()), float(s.npv_hi.median())
            rows.append({"pathway": p, "year": y, "n": len(others) + 1, "median0": m0, "place0": place(m0), "med_lo": lo, "med_hi": hi, "place_lo": place(lo), "place_hi": place(hi),
                         "dport": s.dport.mean(), "dship": s.dship.mean(), "dcarbon": s.dcarbon.mean()})
        v = pd.DataFrame(rows)
        v["chg_lo"], v["chg_hi"] = v.med_lo - v.median0, v.med_hi - v.median0
        v["pct_lo"], v["pct_hi"] = 100 * v.chg_lo / v.median0.abs(), 100 * v.chg_hi / v.median0.abs()
        v["_o"] = v.pathway.map(PATHS.index)
        return v.sort_values(["_o", "year"]).drop(columns="_o").reset_index(drop=True)

    V = {N800: variant(t800), NALL: variant(tall), NLIM: variant(None, CAP_KM), NNONE: variant(None, 0.0)}

    def place_txt(a, b, n):
        return f"{a} of {n}" if a == b else f"{min(a, b)} or {max(a, b)} of {n}"

    head10 = ["Pathway and year", "Modelled case: median NPV", "Place (modelled case)", "800 km cap: median NPV", "Place (800 km cap)", "Change in median NPV", "Change (%)"]
    t10 = [[f"{LABEL[q.pathway]}, {q.year}", fmt(q.median0, 2), f"{q.place0} of {q.n}", rng(q.med_lo, q.med_hi, 2), place_txt(q.place_lo, q.place_hi, q.n), rng(q.chg_lo, q.chg_hi, 2), rng(q.pct_lo, q.pct_hi, 1)]
           for q in V[N800].itertuples()]
    pd.DataFrame(t10, columns=head10).to_csv(out / "TableS7_10_us_npv_both_caps.csv", index=False)

    # ---- carbon intensity with the 800 km selection (emission factor of each start year)
    ci = raw[raw.country == US].merge(r[["pathway_key", "year", "simulation", "k"]], on=["pathway_key", "year", "simulation"], validate="one_to_one")
    ci["total_new"] = ci.production_ci_kgco2_per_kgh2 + np.array([ship[(t800.nearest_port[int(i)], int(y))][1] for i, y in zip(ci.k, ci.year)]) * ci.nh3_kg_per_kgh2eq_conversion_factor
    CI = ci.groupby(["pathway_key", "year"], sort=False).agg(total=("total_ci_kgco2_per_kgh2eq", "median"), total_new=("total_new", "median"), below=("total_ci_kgco2_per_kgh2eq", lambda s: float((s < THRESHOLD).mean())),
                                                 below_new=("total_new", lambda s: float((s < THRESHOLD).mean())))

    # ---- numbers quoted in the text
    L = []
    L.append(f"Constants: pipeline coefficient {coef}; phi {phi:.5f}; markup {100 * markup:.3f}%; tax rate {100 * tax:.2f}%; shipping-carbon effect per tCO2/tNH3: {psi[2030]:.4f} (2030), {psi[2040]:.4f} (2040)")
    L.append("Standard screen (60 cells, 800 km): output table holds " + ("(table not given)" if std_rows is None else f"{std_rows} cells"))
    L.append(f"Wider screen: {len(us)} cells; distance to nearest port {us.distance_km.min():.1f} to {us.distance_km.max():.1f} km; longitude {us.lon.max():.2f} to {us.lon.min():.2f}; latitude {us.lat.min():.2f} to {us.lat.max():.2f}")
    other = us[~us.nearest_port.isin(PACIFIC + GULF)]
    L.append(f"Cells by nearest port: Pacific {int(us.nearest_port.isin(PACIFIC).sum())} {us[us.nearest_port.isin(PACIFIC)].nearest_port.value_counts().to_dict()}; Gulf Coast {int(us.nearest_port.isin(GULF).sum())} "
             f"{us[us.nearest_port.isin(GULF)].nearest_port.value_counts().to_dict()}; other {len(other)} {other.nearest_port.value_counts().to_dict()}")
    w = us[us.distance_km <= CAP_KM]
    L.append(f"Cells within 800 km of a port: {len(w)} {w.nearest_port.value_counts().to_dict()}; nearest cell to a Gulf Coast port {us[us.nearest_port.isin(GULF)].distance_km.min():.1f} km")
    for name, s in SC.items():
        L.append(f"{name}: eligible {s['eligible']}; ports {s['ports']}; LCOE median {s['lcoe'].median():.2f} ({s['lcoe'].min():.2f} to {s['lcoe'].max():.2f}); distance median {s['d'].median():.1f}, mean {s['d'].mean():.1f} "
                 f"({s['d'].min():.1f} to {s['d'].max():.1f}); proxy median {s['z'].median():.1f}; sea route {s['sea'].min():.0f} to {s['sea'].max():.0f} km; shipping {s['ship'].min():.2f} to {s['ship'].max():.2f} USD/tNH3; "
                 f"CO2 {s['co2'].mean():.4f} t/t")
    L.append(f"Cells shared by the 800 km and the 2,000 km selections with all ports: {len(set(zip(t800.lat, t800.lon)) & set(zip(tall.lat, tall.lon)))}; "
             f"the other cells of the 2,000 km selection are {tall[tall.distance_km > CAP_KM].distance_km.min():.1f} to {tall[tall.distance_km > CAP_KM].distance_km.max():.1f} km from port")
    dl = t800.lcoe_usd_per_mwh.mean() - tgulf.lcoe_usd_per_mwh.mean()
    intensity = float(us.nh3_prod_cost_usd_per_t.iloc[0] / us.lcoe_usd_per_mwh.iloc[0])          # MWh/tNH3 of the ranking score
    L.append(f"Mean LCOE proxy of the ten cells: 800 km selection {t800.lcoe_usd_per_mwh.mean():.3f}, modelled {tgulf.lcoe_usd_per_mwh.mean():.3f}, difference {dl:.3f} USD/MWh; at {intensity:.1f} MWh/tNH3 "
             f"{intensity * dl:.2f} USD/tNH3 of levelised cost, times phi {phi * intensity * dl:.3f} USD/tNH3 of NPV before tax")
    L.append(f"Sea route from the Pacific ports: {SC[N800]['sea'].min() / SC[NGULF]['sea'].min() - 1:.1%} to {SC[N800]['sea'].max() / SC[NGULF]['sea'].min() - 1:.1%} longer than from the Gulf Coast")
    for name, v in V.items():
        a, b = v[v.year == 2030].iloc[0], v[v.year == 2040].iloc[0]
        L.append(f"{name}: change in levelised cost: to port {a.dport:.3f}, shipping {a.dship:.3f}, shipping carbon {a.dcarbon:.3f} (2030) and {b.dcarbon:.3f} (2040), total with markup "
                 f"{(1 + markup) * (a.dport + a.dship + a.dcarbon):.3f} and {(1 + markup) * (b.dport + b.dship + b.dcarbon):.3f} USD/tNH3")
        both = pd.concat([v.chg_lo, v.chg_hi]); pct = pd.concat([v.pct_lo, v.pct_hi])
        L.append(f"   change in median NPV over the six cases: {both.min():.3f} to {both.max():.3f} USD/tNH3 ({pct.min():.2f}% to {pct.max():.2f}%)")
        L.append("   places: " + "; ".join(f"{LABEL[q.pathway]} {q.year}: {q.place0} -> {place_txt(q.place_lo, q.place_hi, q.n)}" for q in v.itertuples()))
    g = med[(med.pathway_key == "blue") & (med.year == 2030)].set_index("country").median0
    L.append(f"Blue 2030: Australia {g['Australia']:.2f}, United States {g[US]:.2f}, gap {g['Australia'] - g[US]:.2f}")
    L.append("Carbon intensity (kgCO2e/kgH2-eq), median modelled -> 800 km cap, and share of runs below 3.38: "
             + "; ".join(f"{LABEL[p]} {y}: {q.total:.2f} -> {q.total_new:.2f}, {q.below:.0%} -> {q.below_new:.0%}" for (p, y), q in CI.iterrows()))
    L.append(f"   increase in the median carbon intensity: {(CI.total_new - CI.total).min():.3f} to {(CI.total_new - CI.total).max():.3f} kgCO2e/kgH2-eq")
    (out / "us_cap_headline_numbers.txt").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
