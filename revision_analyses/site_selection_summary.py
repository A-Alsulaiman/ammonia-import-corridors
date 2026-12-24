"""Selection of the production locations: the ten retained cells against the shortlist.

Supplementary Information, Section S7.6 (Reviewer 3, comment 13).

The siting step shortlists the 60 valid cells of a country with the lowest cost of an islanded
wind, solar and battery supply, links each to its nearest export port and retains the ten cells
with the lowest delivered-cost score within the plant-to-port cap:

    score = 10 MWh/tNH3 * electricity-cost proxy (USD/MWh) + pipeline coefficient (USD/tNH3/km) * distance (km)

This script reads the saved table of shortlisted cells of each country and reports how the ten
retained cells compare with the other shortlisted cells. The model is not re-run.

Input (read from the model folder)
-----
trade_version_results/<country>/optimal_locations/ammonia_delivered_costs.csv   shortlisted cells within the cap, with port, distance, electricity-cost proxy and score
trade_version_results/<country>/npv results/v14_DATASET_hourly_highgas.xlsx     sheet Locations: site drawn in each run (check of the ten retained cells)

Output (written to the output folder, by default ``outputs`` next to this script)
------
TableS7_14_site_selection.csv          the ten retained cells against the shortlist, by country
site_selection_cells.csv               every shortlisted cell with its rank and whether it is retained
site_selection_headline_numbers.txt    the numbers quoted in the text
FigS7_2_site_selection.png             electricity-cost proxy against distance to port, by country

Usage
-----
    python site_selection_summary.py path/to/AP_IRA_Model [output folder]
"""
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import openpyxl
import pandas as pd
from matplotlib.lines import Line2D
from matplotlib.ticker import FuncFormatter, MaxNLocator

WORKBOOK = "v14_DATASET_hourly_highgas.xlsx"
US = "United States of America"
US_TARGET_PORTS = ["Port Lavaca", "Corpus Christi", "Deer Park"]   # USA_PRECOMPUTED_TARGET_PORTS in the wrapper
SHORT = {US: "United States"}
SHORTLIST, TOP, CAP_KM, CAP_KM_US = 60, 10, 800, 2000              # settings of the siting step
E_INTENSITY = 10.0                                                 # MWh per tonne of ammonia in the ranking score
FOCAL, OTHER, LINE = "#1B6CA8", "#7F7F7F", "#404040"
STYLE = {"font.size": 9, "axes.titlesize": 9, "axes.labelsize": 9, "legend.fontsize": 8, "xtick.labelsize": 7, "ytick.labelsize": 7,
         "axes.spines.top": False, "axes.spines.right": False, "axes.titlelocation": "left", "axes.titleweight": "regular",
         "xtick.direction": "out", "ytick.direction": "out", "legend.frameon": False, "savefig.dpi": 400, "savefig.bbox": "tight",
         "axes.linewidth": 0.6, "xtick.major.width": 0.6, "ytick.major.width": 0.6, "font.family": "sans-serif"}


def sn(country):
    return SHORT.get(country, country)


def span(lo, hi, d=1, sep=" to "):
    a, b = f"{lo:,.{d}f}", f"{hi:,.{d}f}"
    return a if a == b else f"{a}{sep}{b}"


def haversine(lat1, lon1, lat2, lon2):
    p1, p2, dl = np.radians(lat1), np.radians(lat2), np.radians(lon2 - lon1)
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * 6371.0088 * np.arcsin(np.sqrt(a))


def read_sheet(path, sheet):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    rows = wb[sheet].iter_rows(values_only=True)
    head = [str(h) for h in next(rows)]
    df = pd.DataFrame(list(rows), columns=head)
    wb.close()
    return df


def load_cells(model):
    """Shortlisted cells of every country, ranked by score, with the ten retained cells marked."""
    res = Path(model) / "trade_version_results"
    out = []
    for d in sorted(p for p in res.iterdir() if (p / "optimal_locations" / "ammonia_delivered_costs.csv").exists()):
        cd = pd.read_csv(d / "optimal_locations" / "ammonia_delivered_costs.csv")
        n_table = len(cd)
        if d.name == US:
            cd = cd[cd.nearest_port.isin(US_TARGET_PORTS)]
        kappa = float(cd.pipeline_coeff_usd_per_tkm.iloc[0])
        score = E_INTENSITY * cd.lcoe_usd_per_mwh + kappa * cd.distance_km
        if not np.allclose(score, cd.nh3_delivered_usd_per_t):
            raise ValueError(f"score of {d.name} is not reproduced")
        cd = cd.assign(country=d.name, score=score, kappa=kappa, n_table=n_table).sort_values("score").reset_index(drop=True)
        cd["rank"] = cd.index + 1
        cd["retained"] = cd["rank"] <= TOP
        runs = read_sheet(d / "npv results" / WORKBOOK, "Locations")
        share = 100 * runs["city"].value_counts(normalize=True)          # share of the saved draws that fall on each site
        drawn = runs.drop_duplicates("city")
        if sorted(drawn.distance_km.astype(float).round(1)) != sorted(cd[cd.retained].distance_km.round(1)):
            raise ValueError(f"the ten sites drawn in the runs of {d.name} are not the ten cells with the lowest score")
        cd = cd.assign(draw_min_pct=share.min(), draw_max_pct=share.max())
        out.append(cd[["country", "rank", "retained", "lat", "lon", "nearest_port", "distance_km", "lcoe_usd_per_mwh", "score", "kappa", "n_table",
                       "draw_min_pct", "draw_max_pct"]])
    return pd.concat(out, ignore_index=True)


def summarise(cells):
    rows = []
    for country, cd in cells.groupby("country", sort=True):
        top, rest = cd[cd.retained], cd[~cd.retained]
        pair = np.array([[haversine(a.lat, a.lon, b.lat, b.lon) for b in top.itertuples()] for a in top.itertuples()])
        z = np.sort(cd.score.to_numpy())
        rows.append({"country": country, "n": len(cd), "n_table": int(cd.n_table.iloc[0]), "cap_km": CAP_KM_US if country == US else CAP_KM,
                     "z8": z[7], "z15": z[14], "draw_min_pct": cd.draw_min_pct.iloc[0], "draw_max_pct": cd.draw_max_pct.iloc[0],
                     "z1": top.score.min(), "z10": top.score.max(), "z11": rest.score.min(), "z_last": cd.score.max(), "z_rest_median": rest.score.median(),
                     "z_top_mean": top.score.mean(), "z_rest_mean": rest.score.mean(),
                     "L_top_min": top.lcoe_usd_per_mwh.min(), "L_top_max": top.lcoe_usd_per_mwh.max(), "L_all_min": cd.lcoe_usd_per_mwh.min(), "L_all_max": cd.lcoe_usd_per_mwh.max(),
                     "d_top_min": top.distance_km.min(), "d_top_max": top.distance_km.max(), "d_all_min": cd.distance_km.min(), "d_all_max": cd.distance_km.max(),
                     "ports_top": top.nearest_port.nunique(), "ports_all": cd.nearest_port.nunique(), "span_km": pair.max(),
                     "n_rest_lower_lcoe": int((rest.lcoe_usd_per_mwh < top.lcoe_usd_per_mwh.max()).sum())})
    S = pd.DataFrame(rows)
    S["range_ten_pct"] = 100 * (S.z10 / S.z1 - 1)
    S["eleventh_pct"] = 100 * (S.z11 / S.z10 - 1)
    S["eighth_pct"] = 100 * (S.z8 / S.z10 - 1)
    S["fifteenth_pct"] = 100 * (S.z15 / S.z10 - 1)
    S["rest_median_pct"] = 100 * (S.z_rest_median / S.z1 - 1)
    S["last_pct"] = 100 * (S.z_last / S.z1 - 1)
    S["rest_mean_minus_top_mean"] = S.z_rest_mean - S.z_top_mean
    return S


def make_figure(cells, S, path):
    """Electricity-cost proxy against distance to port for the shortlisted cells of each country."""
    order = [c for c in S.country if c != US] + [US]
    with plt.rc_context(STYLE):
        fig, axes = plt.subplots(5, 3, figsize=(6.18, 8.0), layout="constrained")
        flat = axes.ravel()
        for ax, country in zip(flat, order):
            cd, s = cells[cells.country == country], S[S.country == country].iloc[0]
            rest, top = cd[~cd.retained], cd[cd.retained]
            ax.scatter(rest.distance_km, rest.lcoe_usd_per_mwh, s=9, facecolors="none", edgecolors=OTHER, linewidths=0.6, zorder=2)
            ax.scatter(top.distance_km, top.lcoe_usd_per_mwh, s=11, color=FOCAL, edgecolors="black", linewidths=0.3, zorder=3)
            ax.margins(0.10)
            x0, x1 = ax.get_xlim()
            y0, y1 = ax.get_ylim()
            kappa = cd.kappa.iloc[0]                                   # the line is drawn only where it lies inside the panel
            xs = np.clip(np.array([(s.z10 - E_INTENSITY * y1) / kappa, (s.z10 - E_INTENSITY * y0) / kappa]), x0, x1)
            ax.plot(xs, (s.z10 - kappa * xs) / E_INTENSITY, color=LINE, linewidth=0.7, linestyle=(0, (4, 2)), zorder=1)
            ax.set_xlim(x0, x1)
            ax.set_ylim(y0, y1)
            ax.set_title(sn(country))
            ax.xaxis.set_major_locator(MaxNLocator(4))
            ax.yaxis.set_major_locator(MaxNLocator(4))
            ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:,.0f}"))
        for ax in flat[len(order):]:
            ax.axis("off")
        handles = [Line2D([], [], marker="o", linestyle="none", markersize=4.2, markerfacecolor=FOCAL, markeredgecolor="black", markeredgewidth=0.3),
                   Line2D([], [], marker="o", linestyle="none", markersize=4.0, markerfacecolor="none", markeredgecolor=OTHER, markeredgewidth=0.6),
                   Line2D([], [], color=LINE, linewidth=0.7, linestyle=(0, (4, 2)))]
        legend = flat[len(order)].legend(handles, ["Retained cell (ten per country)", "Other shortlisted cell", "Score of the tenth retained cell"], loc="center left", handlelength=2.2)
        legend.set_in_layout(False)                                    # the legend lies over the two empty slots and must not widen the middle column
        fig.supxlabel("Straight-line distance to the nearest export port (km)", fontsize=9)
        fig.supylabel("Electricity-cost proxy (USD/MWh)", fontsize=9)
        fig.savefig(path)
    return fig


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    model = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parent / "outputs"
    out.mkdir(parents=True, exist_ok=True)
    cells = load_cells(model)
    S = summarise(cells)
    cells.assign(country=cells.country.map(sn)).drop(columns=["kappa", "n_table", "draw_min_pct", "draw_max_pct"]).to_csv(out / "site_selection_cells.csv", index=False, encoding="utf-8-sig")

    # ---- Table S7.14
    T = pd.DataFrame({"Country": S.country.map(sn), "Shortlisted cells": S.n.map(str),
                      "Score of the ten retained cells (USD/tNH3)": [span(a, b) for a, b in zip(S.z1, S.z10)],
                      "Eleventh cell above the tenth (%)": S.eleventh_pct.map(lambda v: f"{v:.2f}"),
                      "Other shortlisted cells: median above the best cell (%)": S.rest_median_pct.map(lambda v: f"{v:.1f}"),
                      "Electricity-cost proxy of the ten (USD/MWh)": [span(a, b) for a, b in zip(S.L_top_min, S.L_top_max)],
                      "Distance to port of the ten (km)": [span(a, b, 0) for a, b in zip(S.d_top_min, S.d_top_max)],
                      "Export ports of the ten": S.ports_top.map(str),
                      "Largest distance between two of the ten (km)": S.span_km.map(lambda v: f"{v:,.0f}")})
    T.to_csv(out / "TableS7_14_site_selection.csv", index=False, encoding="utf-8-sig")
    fig = make_figure(cells, S, out / "FigS7_2_site_selection.png")
    plt.close(fig)

    # ---- headline numbers
    L = []
    add = L.append
    std = S[S.country != US]
    add(f"countries {len(S)}; shortlist size {SHORTLIST}; rows of the saved table: " + ", ".join(f"{sn(c)} {n}" for c, n in zip(S.country, S.n_table)))
    add(f"countries other than the United States whose saved table holds all {SHORTLIST} shortlisted cells (all within {CAP_KM} km): {int((std.n_table == SHORTLIST).sum())} of {len(std)}")
    u = S[S.country == US].iloc[0]
    add(f"United States: {u.n_table} cells in the saved table (wider shortlist, {CAP_KM_US} km cap), {u.n} linked to the Gulf Coast ports")
    add("the ten cells drawn in the runs are the ten cells with the lowest score in every country (checked while loading)")
    add(f"share of the saved draws that fall on one site: {S.draw_min_pct.min():.2f}% to {S.draw_max_pct.max():.2f}% over the ten sites of every country (equal probability gives 10%)")
    for col, label, d in [("range_ten_pct", "score of the tenth cell above the best (%)", 2), ("eleventh_pct", "eleventh cell above the tenth (%)", 2),
                          ("eighth_pct", "eighth cell relative to the tenth (%)", 2), ("fifteenth_pct", "fifteenth cell above the tenth (%)", 2),
                          ("rest_median_pct", "other shortlisted cells, median above the best cell (%)", 1), ("last_pct", "last shortlisted cell above the best (%)", 1),
                          ("rest_mean_minus_top_mean", "mean score of the other cells minus mean score of the ten (USD/tNH3)", 1), ("span_km", "largest distance between two of the ten (km)", 0)]:
        add(f"{label}: {S[col].min():.{d}f} ({sn(S.loc[S[col].idxmin(), 'country'])}) to {S[col].max():.{d}f} ({sn(S.loc[S[col].idxmax(), 'country'])}); by country: "
            + ", ".join(f"{sn(c)} {v:.{d}f}" for c, v in zip(S.country, S[col])))
    add("export ports of the ten: " + ", ".join(f"{sn(c)} {n}" for c, n in zip(S.country, S.ports_top)))
    add(f"distance to port of the ten: {S.d_top_min.min():.1f} km ({sn(S.loc[S.d_top_min.idxmin(), 'country'])}) to {std.d_top_max.max():.1f} km ({sn(std.loc[std.d_top_max.idxmax(), 'country'])}) outside the United States; United States {u.d_top_min:.1f} to {u.d_top_max:.1f} km")
    add("other shortlisted cells with a lower electricity-cost proxy than at least one retained cell: " + ", ".join(f"{sn(c)} {n}" for c, n in zip(S.country, S.n_rest_lower_lcoe))
        + f"; countries with at least one: {int((S.n_rest_lower_lcoe > 0).sum())}")
    add("electricity-cost proxy, all shortlisted cells (USD/MWh): " + ", ".join(f"{sn(c)} {span(a, b)}" for c, a, b in zip(S.country, S.L_all_min, S.L_all_max)))
    (out / "site_selection_headline_numbers.txt").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
