"""Stress test of the shipping leg.

Supplementary Information, Section S7.5 (Reviewer 1, comment 7).

The cash-flow model charges each cargo the mid cost of the selected route from the
export port to Rotterdam and the emissions of that route at the mid emission factor.
These values do not vary with weather, port congestion, canal delays or charter rates.
This script applies stress cases to the shipping cost and the shipping emissions of
every saved run and reports what follows for the levelised cost, for normalised NPV,
for the country rankings and for the carbon intensity. The model is not re-run:

    largest fall in NPV, a run = (1 + m) * (phi * extra cost + psi * extra CO2)
    smallest fall in NPV       = (1 - tax rate) * largest fall

with m the distribution and R&D markup on operating costs, phi the ratio of discounted
to undiscounted lifetime output (Section S7.2) and psi the NPV effect of the shipping
carbon cost per tonne of CO2 emitted per tonne of ammonia, taken from the saved cost
effects of each country and year. Tax is charged on positive monthly net revenue only,
so the two limits bracket the fall in every run and therefore the fall of the median.

Stress cases (each applied to every cargo over the whole operating life)
------------
high      the high case of the route module: cost and emission factor 30% above the mid values
drivers   the four cost drivers of the route module's own Monte Carlo at their worst together
          (fuel price, charter rate, speed, load factor); emissions as modelled
suez      Suez Canal closed: the route that avoids it, with its cost and emissions
delay30   30 days of waiting per voyage, charged at the hire share of a day's sailing
all       all at once: the route avoiding the Suez Canal, cost drivers at their worst,
          30 days of waiting at twice the reference hire, emission factor 30% higher
(p95, charter4 and delay10 are computed for the text only)

Input (read from the model folder)
-----
input_parameters.json                                              financial inputs and markup
npv_effects_cost_structure_country_breakdown_eligible_only.csv     mean NPV effect of each cost component, per case
npv_ci_run_level_values_eligible_only.csv                          run-level NPV and carbon intensity, 4,000 runs per case
trade_version_results/<country>/npv results/v14_DATASET_hourly_highgas.xlsx    sheet Locations: port, shipping cost and CO2 of each run
trade_version_results/<country>/<port>/shipping_route_<port>_Rotterdam_summary.csv           selected route of each port
trade_version_results/<country>/<port>/shipping_route_<port>_Rotterdam_routes_plot_metadata.json   routes with and without canals
optional third argument: TableS7_2_unresolved_comparisons.csv of Section S7.1, to mark statistical ties

Output (written to the output folder, by default ``outputs`` next to this script)
------
TableS7_11_shipping_leg.csv              the shipping leg in the model, by country
TableS7_12_stress_by_country.csv         extra shipping cost and largest fall in median NPV, by country and case
TableS7_13_rankings_under_stress.csv     pairs of countries that change order, by case
shipping_stress_by_case.csv              all 58 cases, all stress cases, both limits, carbon intensity
shipping_stress_pairs.csv                every pair of countries within a ranking, by stress case
shipping_stress_headline_numbers.txt     the numbers quoted in the text

Usage
-----
    python shipping_stress_test.py path/to/AP_IRA_Model [output folder] [ties table]
"""
import itertools
import json
import re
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
WORKBOOK = "v14_DATASET_hourly_highgas.xlsx"
US = "United States of America"
SHORT = {US: "United States"}
DASH = "\u2013"

# ---- constants of the shipping module (Shipping_route_model.py) and of input preparation
EUR_USD = 1.0821                           # euro-to-dollar rate applied to the shipping cost (Section S2.6.5)
CARGO_T = 50_000.0
KM_PER_NM = 1.852
LHV_MWH_PER_T = 5.17
A_SCH, B_SCH = 0.0006, 0.2782              # EUR/MWh per km and EUR/MWh: mid cost, 2030
EF_MODEL = 9.0                             # g CO2 per tonne and nautical mile in the cash-flow model (both start years)
EF_BY_YEAR = {2030: 9.0, 2040: 7.0}        # g CO2 per tonne and nautical mile in the carbon-intensity results
HIGH = 1.3                                 # high case of the route module, cost and emission factor
SUEZ_TOLL_EUR = 300_000.0                  # per cargo; enters the choice of route only
REF_SPEED_KN = 14.0
# Monte Carlo of the route module (run_monte_carlo_for_routes): triangular (low, mode, high)
MC = {"fuel": (250.0, 500.0, 800.0), "charter": (15_000.0, 25_000.0, 50_000.0), "speed": (12.0, 14.0, 15.5), "load": (0.45, 0.75, 0.90)}
SHARE_FUEL, SHARE_HIRE, SHARE_OTHER = 0.5, 0.3, 0.2
DELAY_DAYS, DELAY_DAYS_SHORT, HIRE_MULTIPLE_ALL, CHARTER_MULTIPLE = 30, 10, 2.0, 4.0
THRESHOLD = 3.38                           # kgCO2e/kgH2-eq, low-carbon threshold used in the main article
CASES = ["high", "drivers", "suez", "delay30", "all"]
EXTRA = ["p95", "charter4", "delay10"]
CASE_LABEL = {"high": "High case (cost and emission factor +30%)", "drivers": "Cost drivers at their worst (cost +96%)", "suez": "Suez Canal closed (Cape route)",
              "delay30": "Delay of 30 days per voyage", "all": "All at once", "p95": "95th percentile of the cost factor", "charter4": "Charter rate four times the reference",
              "delay10": "Delay of 10 days per voyage"}


def cost_factor(fuel, charter, speed, load):
    """Cost relative to the mid cost in the Monte Carlo of the route module."""
    return SHARE_FUEL * (fuel / 500.0) * (speed / 14.0) ** 3 + SHARE_HIRE * (charter / 25_000.0) * (14.0 / speed) + SHARE_OTHER * (0.75 / load)


def route_cost_eur(d_nm):
    """Mid cost of a route in 2030, EUR per tonne of ammonia."""
    return (A_SCH * d_nm * KM_PER_NM + B_SCH) * LHV_MWH_PER_T


def norm(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def sn(country):
    return SHORT.get(country, country)


def passes_panama(folder):
    """True if the saved route of the port runs through the Panama Canal (geometry of the Monte Carlo results file)."""
    files = sorted(folder.glob("*_mc_results.xlsx"))
    if not files:
        return None
    wb = openpyxl.load_workbook(files[0], read_only=True)
    rows = wb.active.iter_rows(values_only=True)
    head = list(next(rows))
    iw, isc = head.index("route_wkt"), head.index("route_scenario")
    wkt = next(r[iw] for r in rows if r[isc] == "all_canals")
    wb.close()
    pts = np.array([[float(v) for v in q.split()] for q in re.search(r"\((.*)\)", wkt).group(1).split(",")])
    return bool(((pts[:, 0] > -80.5) & (pts[:, 0] < -79.0) & (pts[:, 1] > 8.0) & (pts[:, 1] < 10.0)).any())


def read_sheet(path, sheet):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    rows = wb[sheet].iter_rows(values_only=True)
    head = [str(h) for h in next(rows)]
    df = pd.DataFrame(list(rows), columns=head)
    wb.close()
    return df


def span(lo, hi, d=1, sep=" to "):
    a, b = f"{lo:,.{d}f}", f"{hi:,.{d}f}"
    return a if a == b else f"{a}{sep}{b}"


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    model = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parent / "outputs"
    ties_path = Path(sys.argv[3]) if len(sys.argv) > 3 else None
    out.mkdir(parents=True, exist_ok=True)
    res = model / "trade_version_results"

    # ---- constants of the cash-flow model
    fin = json.loads((model / "input_parameters.json").read_text(encoding="utf-8"))
    fi, mi = fin["financial_inputs"], fin["MI_OPEX_inputs"]
    tax = fi["federal_tax"] + fi["state_tax"]
    rate = fi["equity"] * fi["return_on_equity"] + (1 - fi["equity"]) * fi["cost_of_debt"] * (1 - tax)
    c, life = fi["construction_time"], OPERATING_MONTHS
    disc = (1 + rate / 12) ** -np.arange(c + 1, c + life + 1)
    phi = float(disc.sum() / life)
    markup = mi["distribution_and_marketing"] * (1 + mi["R&D costs"])
    keep = 1 - tax
    weight = {n: float(disc[: 12 * n].sum() / disc.sum()) for n in (1, 3, 5, 10)}     # share of discounted output in the first n operating years

    # ---- cost factor of the route module's Monte Carlo: extremes and distribution
    corners = [cost_factor(*v) for v in itertools.product(*[(MC[k][0], MC[k][2]) for k in ("fuel", "charter", "speed", "load")])]
    f_max, f_min = max(corners), min(corners)
    worst = {"fuel": MC["fuel"][2], "charter": MC["charter"][2], "speed": MC["speed"][2], "load": MC["load"][0]}
    if abs(cost_factor(**worst) - f_max) > 1e-12:
        raise ValueError("the largest cost factor is not at the expected corner")
    rng = np.random.default_rng(42)
    draw = {k: rng.triangular(*MC[k], size=2_000_000) for k in MC}
    f_draw = cost_factor(draw["fuel"], draw["charter"], draw["speed"], draw["load"])
    f_q = {q: float(np.quantile(f_draw, q)) for q in (0.05, 0.5, 0.95, 0.99)}
    single = {"fuel": cost_factor(MC["fuel"][2], 25_000.0, 14.0, 0.75), "charter": cost_factor(500.0, MC["charter"][2], 14.0, 0.75),
              "speed": cost_factor(500.0, 25_000.0, MC["speed"][2], 0.75), "load": cost_factor(500.0, 25_000.0, 14.0, MC["load"][0])}
    day_usd = SHARE_HIRE * A_SCH * LHV_MWH_PER_T * REF_SPEED_KN * 24 * KM_PER_NM * EUR_USD      # a day of waiting, USD per tonne
    toll_usd = SUEZ_TOLL_EUR / CARGO_T * EUR_USD

    # ---- routes of each export port
    ports = []
    for f in sorted(res.glob("*/*/shipping_route_*_Rotterdam_summary.csv")):
        s = pd.read_csv(f)
        r = s[(s.year == 2030) & (s.decarbonisation_scenario == "bau")].iloc[0]
        meta = json.loads(next(f.parent.glob("*_routes_plot_metadata.json")).read_text(encoding="utf-8"))
        routes = meta["deduplicated_routes"]
        base = next(x for x in routes if "all_canals" in x["represented_scenarios"])
        alt = next(x for x in routes if "avoid_suez_and_panama" in x["represented_scenarios"])
        if abs(base["distance_nm"] - r.distance_nm) > 1e-6 or abs(route_cost_eur(r.distance_nm) - r.cost_eur_per_t_mid) > 1e-6:
            raise ValueError(f"route summary of {r.origin} is not reproduced")
        if abs(r.cost_eur_per_t_high - HIGH * r.cost_eur_per_t_mid) > 1e-6:
            raise ValueError(f"high case of {r.origin} is not {HIGH} times the mid cost")
        ports.append({"country": f.parent.parent.name, "port": r.origin, "key": norm(r.origin), "base_nm": base["distance_nm"], "suez": bool(base["uses_suez"]),
                      "panama_flag": bool(base["uses_panama"]), "panama_geometry": passes_panama(f.parent), "alt_nm": alt["distance_nm"], "alt_suez": bool(alt["uses_suez"]),
                      "cost_mid_eur": r.cost_eur_per_t_mid})
    ports = pd.DataFrame(ports).drop_duplicates(["country", "key"])

    # ---- run-level results with the port, shipping cost and shipping CO2 of each run
    raw = pd.read_csv(model / "npv_ci_run_level_values_eligible_only.csv", usecols=["country", "year", "simulation", "pathway_key", "npv", "production_ci_kgco2_per_kgh2",
                                                                                    "shipping_ci_kgco2_per_kgh2eq", "total_ci_kgco2_per_kgh2eq", "nh3_kg_per_kgh2eq_conversion_factor"])
    loc = []
    for cname in sorted(raw.country.unique()):
        t = read_sheet(res / cname / "npv results" / WORKBOOK, "Locations")
        t["country"] = cname
        loc.append(t[["country", "time", "simulation", "selected_port", "shipping_cost_usd_per_tnh3", "shipping_co2_t_per_tnh3"]])
    loc = pd.concat(loc, ignore_index=True)
    loc["year"] = loc.time.map(MODEL_YEAR)
    loc["key"] = loc.selected_port.map(norm)
    runs = raw.merge(loc.drop(columns="time"), on=["country", "year", "simulation"], how="left", validate="many_to_one")
    runs = runs.merge(ports, on=["country", "key"], how="left", validate="many_to_one").rename(columns={"pathway_key": "pathway"})
    if runs.base_nm.isna().any():
        raise ValueError("a port drawn in the runs has no route file")
    if not (np.allclose(runs.shipping_cost_usd_per_tnh3, runs.cost_mid_eur * EUR_USD, atol=1e-6) and np.allclose(runs.shipping_co2_t_per_tnh3, EF_MODEL * 1e-6 * runs.base_nm, atol=1e-9)):
        raise ValueError("shipping cost or CO2 of the runs is not reproduced from the route files")
    used = runs.drop_duplicates(["country", "key"])[["country", "key"]]
    ports = ports.merge(used, on=["country", "key"])                       # ports drawn in the runs only

    # ---- saved cost effects: phi on the shipping cost, psi for the shipping carbon cost, full levelised cost
    eff = pd.read_csv(model / "npv_effects_cost_structure_country_breakdown_eligible_only.csv")
    eff = eff.assign(pathway=eff.technology.map(TECH), year=eff.display_year)
    idx = ["pathway", "year", "country"]
    piv = eff.pivot_table(index=idx, columns="parameter", values="mean_effect_on_NPV", aggfunc="sum")
    means = runs.groupby(idx).agg(ship=("shipping_cost_usd_per_tnh3", "mean"), co2=("shipping_co2_t_per_tnh3", "mean"), median0=("npv", "median"), n=("npv", "size"))
    S = means.join(piv[["Shipping cost", "Shipping carbon cost"]]).join((-piv.sum(axis=1) / phi).rename("L_total")).reset_index()
    if not np.allclose(S["Shipping cost"], -phi * S.ship, rtol=1e-6):
        raise ValueError("saved shipping-cost effect is not phi times the mean shipping cost")
    S["psi"] = -S["Shipping carbon cost"] / S.co2
    psi = S.groupby(["country", "year"]).psi.agg(["min", "max", "mean"])
    if ((psi["max"] - psi["min"]) / psi["mean"]).max() > 1e-6:
        raise ValueError("psi differs between the pathways of a country and year")
    runs = runs.merge(psi["mean"].rename("psi").reset_index(), on=["country", "year"], validate="many_to_one").reset_index(drop=True)
    s0, e0 = runs.shipping_cost_usd_per_tnh3.values, runs.shipping_co2_t_per_tnh3.values
    S["share0"] = 100 * (S["Shipping cost"] + S["Shipping carbon cost"]) / (-phi * S.L_total)          # of the full levelised cost

    # ---- stress cases: extra shipping cost (USD/t) and extra shipping CO2 (t/t) of every run
    alt_cost = route_cost_eur(runs.alt_nm.values) * EUR_USD
    alt_e = EF_MODEL * 1e-6 * runs.alt_nm.values
    zero = np.zeros(len(runs))
    stress = {
        "high": ((HIGH - 1) * s0, (HIGH - 1) * e0),
        "drivers": ((f_max - 1) * s0, zero),
        "suez": (alt_cost - s0, alt_e - e0),
        "delay30": (DELAY_DAYS * day_usd + zero, zero),
        "all": (f_max * alt_cost - s0 + DELAY_DAYS * HIRE_MULTIPLE_ALL * day_usd, HIGH * alt_e - e0),
        "p95": ((f_q[0.95] - 1) * s0, zero),
        "charter4": (SHARE_HIRE * (CHARTER_MULTIPLE - 1) * s0, zero),
        "delay10": (DELAY_DAYS_SHORT * day_usd + zero, zero),
    }
    conv = runs.nh3_kg_per_kgh2eq_conversion_factor.values
    ship_ci = np.array([EF_BY_YEAR[y] for y in runs.year]) * runs.base_nm.values / 1e6 * conv
    prod_ci = runs.production_ci_kgco2_per_kgh2.values
    if not (np.allclose(ship_ci, runs.shipping_ci_kgco2_per_kgh2eq, atol=1e-6) and np.allclose(prod_ci + ship_ci, runs.total_ci_kgco2_per_kgh2eq, atol=1e-6)):
        raise ValueError("carbon intensity of the runs is not reproduced")
    ratio = runs.alt_nm.values / runs.base_nm.values
    ci_mult = {"high": HIGH + zero, "suez": ratio, "all": HIGH * ratio}
    runs["ci_base"] = prod_ci + ship_ci
    for k, (ds, de) in stress.items():
        fall = (1 + markup) * (phi * ds + runs.psi.values * de)
        runs[f"ds_{k}"], runs[f"lev_{k}"] = ds, (1 + markup) * (ds + runs.psi.values * de / phi)
        runs[f"lo_{k}"], runs[f"hi_{k}"] = runs.npv.values - fall, runs.npv.values - keep * fall
        if k in ci_mult:
            runs[f"ci_{k}"] = prod_ci + ci_mult[k] * ship_ci

    rows = []
    for (p, y, cname), g in runs.groupby(idx):
        r = {"pathway": p, "year": y, "country": cname, "median0": g.npv.median(), "ci_median0": g.ci_base.median(), "below0": 100 * (g.ci_base < THRESHOLD).mean()}
        for k in stress:
            r[f"ds_{k}"], r[f"lev_{k}"] = g[f"ds_{k}"].mean(), g[f"lev_{k}"].mean()
            r[f"med_lo_{k}"], r[f"med_hi_{k}"] = g[f"lo_{k}"].median(), g[f"hi_{k}"].median()
            r[f"fall_max_{k}"], r[f"fall_min_{k}"] = r["median0"] - r[f"med_lo_{k}"], r["median0"] - r[f"med_hi_{k}"]
            if k in ci_mult:
                r[f"ci_median_{k}"], r[f"below_{k}"] = g[f"ci_{k}"].median(), 100 * (g[f"ci_{k}"] < THRESHOLD).mean()
        rows.append(r)
    C = pd.DataFrame(rows).merge(S[idx + ["ship", "co2", "L_total", "share0", "psi"]], on=idx, validate="one_to_one")
    de_all = pd.Series(stress["all"][1], index=runs.index).groupby([runs[c] for c in idx]).mean().rename("de_all").reset_index()
    C = C.merge(de_all, on=idx, validate="one_to_one")
    extra_all = C.ds_all + C.psi * C.de_all / phi                                   # extra levelised cost before the markup
    C["share_all"] = 100 * (C.share0 / 100 * C.L_total + extra_all) / (C.L_total + (1 + markup) * extra_all)
    C["_o"] = C.pathway.map(PATHS.index)
    C = C.sort_values(["_o", "year", "median0"], ascending=[True, True, False]).drop(columns="_o").reset_index(drop=True)
    C["place0"] = C.groupby(["pathway", "year"]).median0.rank(ascending=False).astype(int)
    for k in stress:
        for lim in ("lo", "hi"):
            C[f"place_{lim}_{k}"] = C.groupby(["pathway", "year"])[f"med_{lim}_{k}"].rank(ascending=False).astype(int)
        C[f"fall_pct_{k}"] = 100 * C[f"fall_max_{k}"] / C.median0.abs()

    # ---- every pair of countries within a ranking: does the order change?
    ties = set()
    if ties_path and ties_path.exists():
        t = pd.read_csv(ties_path)
        name = {"Countries, grey ammonia": "gray", "Countries, blue ammonia": "blue", "Countries, green ammonia": "green"}
        ties = {(name[r["Comparison"]], int(r["Year"]), frozenset([r["Higher median"], r["Lower median"]])) for _, r in t.iterrows() if r["Comparison"] in name}
    pairs = []
    for p in PATHS:
        for y in YEARS:
            s = C[(C.pathway == p) & (C.year == y)].sort_values("median0", ascending=False).reset_index(drop=True)
            for i in range(len(s)):
                for j in range(i + 1, len(s)):
                    a, b = s.loc[i], s.loc[j]
                    row = {"pathway": p, "year": y, "upper": sn(a.country), "lower": sn(b.country), "place": i + 1, "gap": a.median0 - b.median0,
                           "tie": (p, y, frozenset([sn(a.country), sn(b.country)])) in ties}
                    for k in stress:
                        row[f"changes_{k}"] = bool(a[f"med_hi_{k}"] < b[f"med_lo_{k}"])            # whatever the tax response of the two countries
                        row[f"same_{k}"] = bool(a[f"med_lo_{k}"] < b[f"med_lo_{k}"] and a[f"med_hi_{k}"] < b[f"med_hi_{k}"])   # with the same tax response in both
                        row[f"could_{k}"] = bool(a[f"med_lo_{k}"] < b[f"med_hi_{k}"])               # for some tax response
                    pairs.append(row)
    PR = pd.DataFrame(pairs)

    def first_places(k):
        notes = []
        for p in PATHS:
            for y in YEARS:
                s = C[(C.pathway == p) & (C.year == y)]
                a = s.loc[s.median0.idxmax()]
                rest = s[s.country != a.country]
                sure = rest[rest[f"med_lo_{k}"] > a[f"med_hi_{k}"]]
                may = rest[(rest[f"med_hi_{k}"] > a[f"med_lo_{k}"]) & ~(rest[f"med_lo_{k}"] > a[f"med_hi_{k}"])]
                if len(sure):
                    notes.append((p, y, sn(a.country), "passed by " + ", ".join(sn(x) for x in sure.sort_values(f"med_lo_{k}", ascending=False).country)))
                elif len(may):
                    notes.append((p, y, sn(a.country), "could be passed by " + ", ".join(sn(x) for x in may.country)))
        return notes

    def new_first(notes):
        """Country that takes first place from the leader of the model whatever the tax response, with the rankings concerned."""
        by = {}
        for p, y, _, w in notes:
            if w.startswith("passed by "):
                by.setdefault(w[10:].split(", ")[0], []).append(f"{LABEL[p].lower()} {y}")
        return "; ".join(f"{k} ({', '.join(v)})" for k, v in by.items()) or "None"

    # ---- Table S7.11: the shipping leg in the model, by country
    t11 = []
    for cname, g in ports.groupby("country"):
        rr = runs[runs.country == cname]
        cc = C[C.country == cname]
        canal = "Suez" if g.suez.all() else ("Panama" if (g.panama_flag | (g.panama_geometry == True)).all() else ("No canal" if not g.suez.any() else "mixed"))
        t11.append({"Country": sn(cname), "Export ports": len(g), "Sea route (km)": span(g.base_nm.min() * KM_PER_NM, g.base_nm.max() * KM_PER_NM, 0),
                    "Canal on the route": canal, "Shipping cost: mean (range over ports) (USD/tNH3)": f"{rr.shipping_cost_usd_per_tnh3.mean():.1f}" + ("" if len(g) == 1 or np.ptp(g.cost_mid_eur) < 1e-9 else f" ({span(g.cost_mid_eur.min() * EUR_USD, g.cost_mid_eur.max() * EUR_USD)})"),
                    "Share of full levelised cost (%)": span(cc.share0.min(), cc.share0.max(), 2),
                    "Route avoiding the Suez Canal (km)": span(g.alt_nm.min() * KM_PER_NM, g.alt_nm.max() * KM_PER_NM, 0) if g.suez.all() else DASH, "_s": rr.shipping_cost_usd_per_tnh3.mean()})
    T11 = pd.DataFrame(t11).sort_values("_s", ascending=False).drop(columns="_s")
    T11.to_csv(out / "TableS7_11_shipping_leg.csv", index=False, encoding="utf-8-sig")

    # ---- Table S7.12: stress cases by country
    order = T11.Country.tolist()
    t12 = []
    for cname in order:
        cc = C[C.country.map(sn) == cname]
        row = {"Country": cname}
        for k in ["high", "drivers", "suez", "all"]:
            none = k == "suez" and cc[f"ds_{k}"].abs().max() < 1e-9
            row[f"{k}: extra shipping cost (USD/tNH3)"] = DASH if none else f"{cc[f'ds_{k}'].mean():.1f}"
            row[f"{k}: largest fall in median NPV (USD/tNH3)"] = DASH if none else f"{cc[f'fall_max_{k}'].max():.2f}"
        t12.append(row)
    T12 = pd.DataFrame(t12)
    T12.to_csv(out / "TableS7_12_stress_by_country.csv", index=False, encoding="utf-8-sig")

    # ---- Table S7.13: rankings under stress
    t13 = []
    for k in CASES:
        ch = PR[PR[f"changes_{k}"]]
        unchanged = sum(bool((g[f"place_lo_{k}"] == g.place0).all() and (g[f"place_hi_{k}"] == g.place0).all()) for _, g in C.groupby(["pathway", "year"]))
        fp = first_places(k)
        t13.append({"Stress case": CASE_LABEL[k], "Pairs that change order (of %d)" % len(PR): len(ch), "of which statistical ties": int(ch.tie.sum()),
                    "Largest modelled gap of such a pair (USD/tNH3)": (f"{ch.gap.max():.2f}" if len(ch) else DASH),
                    "Further pairs that could change order": int((PR[f"could_{k}"] & ~PR[f"changes_{k}"]).sum()), "Rankings with every place unchanged (of 6)": unchanged,
                    "New first place": new_first(fp)})
    T13 = pd.DataFrame(t13)
    T13.to_csv(out / "TableS7_13_rankings_under_stress.csv", index=False, encoding="utf-8-sig")
    C.to_csv(out / "shipping_stress_by_case.csv", index=False, encoding="utf-8-sig")
    PR.to_csv(out / "shipping_stress_pairs.csv", index=False, encoding="utf-8-sig")

    # ---- headline numbers
    L = []
    add = L.append
    add(f"constants: tax {tax:.4f}, discount rate {100 * rate:.4f}%/yr, phi {phi:.5f}, markup {markup:.5f}, euro-to-dollar {EUR_USD}")
    add(f"cases {len(C)}, runs {len(runs)}, pairs {len(PR)}, ports drawn {len(ports)}")
    add("ports whose route uses the Suez Canal: " + ", ".join(f"{sn(cn)} {int(g.suez.sum())} of {len(g)}" for cn, g in ports.groupby("country") if g.suez.any())
        + "; flagged for the Panama Canal: " + (", ".join(ports[ports.panama_flag].port) or "none") + "; passing it by route geometry: " + (", ".join(ports[ports.panama_geometry == True].port) or "none"))
    add(f"shipping cost in the model, by port: {ports.cost_mid_eur.min() * EUR_USD:.2f} to {ports.cost_mid_eur.max() * EUR_USD:.2f} USD/t; mean by country {means.ship.groupby('country').mean().min():.2f} to {means.ship.groupby('country').mean().max():.2f}")
    add(f"shipping cost plus shipping carbon cost, share of full levelised cost over the 58 cases: {C.share0.min():.2f}% to {C.share0.max():.2f}%; with all stresses at most {C.share_all.max():.1f}% "
        f"({C.loc[C.share_all.idxmax(), 'country']} {C.loc[C.share_all.idxmax(), 'pathway']} {C.loc[C.share_all.idxmax(), 'year']})")
    add(f"cost factor of the route module's Monte Carlo: smallest {f_min:.4f}, largest {f_max:.4f}; 5th, 50th, 95th, 99th percentile {f_q[0.05]:.3f}, {f_q[0.5]:.3f}, {f_q[0.95]:.3f}, {f_q[0.99]:.3f} (2,000,000 draws)")
    add("one driver at its worst: " + ", ".join(f"{k} {v:.3f}" for k, v in single.items()))
    add(f"a day of waiting: {day_usd:.4f} USD/t ({day_usd * CARGO_T:,.0f} USD per day for a {CARGO_T:,.0f} t cargo); 10 days {10 * day_usd:.2f}, 30 days {30 * day_usd:.2f} USD/t")
    add(f"Suez toll of the route module: {SUEZ_TOLL_EUR / CARGO_T:.2f} EUR/t = {toll_usd:.2f} USD/t; high case adds {((HIGH - 1) * ports[ports.suez].cost_mid_eur * EUR_USD).min():.2f} to {((HIGH - 1) * ports[ports.suez].cost_mid_eur * EUR_USD).max():.2f} USD/t at the ports that use the canal")
    add("ratio of the route avoiding the Suez Canal to the modelled route, by country: " + "; ".join(f"{sn(cn)} {span((g.alt_nm / g.base_nm).min(), (g.alt_nm / g.base_nm).max(), 2)}" for cn, g in ports[ports.suez].groupby("country")))
    add("share of discounted output in the first 1, 3, 5, 10 operating years: " + ", ".join(f"{100 * weight[n]:.2f}%" for n in (1, 3, 5, 10)))
    for k in CASES + EXTRA:
        byc = C.groupby("country").agg(ds=(f"ds_{k}", "mean"), fall=(f"fall_max_{k}", "max"))
        byc = byc[byc.ds.abs() > 1e-9]
        ch = PR[PR[f"changes_{k}"]]
        add("")
        add(f"[{k}] {CASE_LABEL[k]}")
        add(f"  extra shipping cost by country {byc.ds.min():.1f} ({sn(byc.ds.idxmin())}) to {byc.ds.max():.1f} ({sn(byc.ds.idxmax())}) USD/t; largest fall in median NPV by country {byc.fall.min():.2f} ({sn(byc.fall.idxmin())}) to {byc.fall.max():.2f} ({sn(byc.fall.idxmax())})")
        add(f"  fall over the 58 cases: {C[f'fall_max_{k}'].min():.2f} to {C[f'fall_max_{k}'].max():.2f} USD/t, {C[f'fall_pct_{k}'].min():.1f}% to {C[f'fall_pct_{k}'].max():.1f}% of the absolute median NPV")
        add(f"  pairs that change order whatever the tax response: {len(ch)} (ties {int(ch.tie.sum())}; largest gap {ch.gap.max() if len(ch) else 0:.2f}); with the same tax response in both countries: {int(PR[f'same_{k}'].sum())}; "
            f"further pairs that could change: {int((PR[f'could_{k}'] & ~PR[f'changes_{k}']).sum())}")
        for _, r in ch.iterrows():
            add(f"     {LABEL[r.pathway]} {r.year}: {r.upper} / {r.lower} (place {r.place}, {r.gap:.2f} apart{', statistical tie' if r.tie else ''})")
        for p, y, a, w in first_places(k):
            add(f"  first place, {LABEL[p].lower()} {y}: {a} {w}")
        if k in ("suez", "all", "high"):
            for cn in ["Egypt", "Saudi Arabia", "Oman", "United Arab Emirates", "Australia"]:
                cc = C[C.country == cn]
                add(f"  {cn}: extra cost {cc[f'ds_{k}'].mean():.1f} USD/t, largest fall {cc[f'fall_max_{k}'].max():.2f} ({keep * cc[f'fall_max_{k}'].max():.2f} with the full tax response)")
    add("")
    add("order of the first five countries by median NPV at the pre-tax limit")
    for p in PATHS:
        for y in YEARS:
            s = C[(C.pathway == p) & (C.year == y)]
            add(f"  {LABEL[p]} {y}: modelled " + " > ".join(sn(x) for x in s.sort_values("median0", ascending=False).country[:5]))
            for k in CASES:
                add(f"      {k:8s} " + " > ".join(sn(x) for x in s.sort_values(f"med_lo_{k}", ascending=False).country[:5]) + "   | after tax: " + " > ".join(sn(x) for x in s.sort_values(f"med_hi_{k}", ascending=False).country[:5]))
    add("")
    add(f"carbon intensity (kgCO2e/kgH2-eq; threshold {THRESHOLD}): median and share of runs below the threshold")
    for k in ("high", "suez", "all"):
        d = C[f"ci_median_{k}"] - C.ci_median0
        add(f"  [{k}] increase of the median {d[d > 1e-9].min():.3f} to {d.max():.3f}")
    crossing = C[(C.pathway != "gray")]
    crossing = crossing[[any(abs(r[f"below_{k}"] - r.below0) > 1e-9 for k in ("high", "suez", "all")) or any((r[f"ci_median_{k}"] < THRESHOLD) != (r.ci_median0 < THRESHOLD) for k in ("high", "suez", "all")) for _, r in crossing.iterrows()]]
    for _, r in crossing.iterrows():
        add(f"  {LABEL[r.pathway]} {r.year} {sn(r.country)}: modelled {r.ci_median0:.3f} ({r.below0:.1f}% below); high {r.ci_median_high:.3f} ({r.below_high:.1f}%); Suez closed {r.ci_median_suez:.3f} ({r.below_suez:.1f}%); all {r.ci_median_all:.3f} ({r.below_all:.1f}%)")
    for p in PATHS:
        s = C[C.pathway == p]
        add(f"  {LABEL[p]}: median modelled {s.ci_median0.min():.3f} to {s.ci_median0.max():.3f}; with all stresses {s.ci_median_all.min():.3f} to {s.ci_median_all.max():.3f}; "
            f"cases whose median is below the threshold: modelled {int((s.ci_median0 < THRESHOLD).sum())}, high {int((s.ci_median_high < THRESHOLD).sum())}, Suez closed {int((s.ci_median_suez < THRESHOLD).sum())}, all {int((s.ci_median_all < THRESHOLD).sum())} of {len(s)}")
    (out / "shipping_stress_headline_numbers.txt").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
