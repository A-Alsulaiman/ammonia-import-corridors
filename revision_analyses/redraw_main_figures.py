"""Main-text figures redrawn at the printed width with larger text (Reviewer 3, comment 14).

The five figures of the main text are drawn at the width at which the manuscript prints them
(16 cm), so that a text size in points in this script is the size on the page. Text is 7 pt or
larger: 9 pt for axis titles and panel titles, 8 pt for legends and call-out names, 7 pt for tick
labels, port names and the text of the workflow diagram. The model is not re-run; every figure is
drawn from saved outputs.

Fig. 1  workflow of the model: drawn here from the lists INPUTS and FIG1_ROWS (no data)
Fig. 2  world map of the partner countries with a small map of the ten sites of each country
Fig. 3  one map per country with the ten sites, their export ports and the site-to-port links
Fig. 4  shipping cost and shipping emissions to Rotterdam by country and year
Fig. 5  net present value and carbon intensity by pathway, country and year

Figs. 2 and 3 are drawn with the functions of the two map scripts of the model folder, which are
loaded as they are and given other sizes; the statistics of Figs. 4 and 5 are the saved summaries
written by the two box-plot scripts.

Input (read from the model folder)
-----
generate_renewable_locations_shipping_map_v17.py        map script behind Fig. 2
generate_country_locations_ports_grid_map_v12.py        map script behind Fig. 3
List of Countries.xlsx                                  country names and ISO3 codes
trade_version_results/<country>/optimal_locations/      site and port tables read by the map scripts
.data/ne_10m_admin_0_countries.zip                      country outlines (Natural Earth 1:10m)
.ocean_cache/ne_10m_land.zip                            coastlines (Natural Earth 1:10m)
Trade_version/Shipping_Lanes_v1.geojson                 shipping lanes
shipping_bau_country_quantile_summary_usd_cost.csv      statistics of Fig. 4
npv_ci_country_quantile_summary_eligible_only.csv       statistics of Fig. 5

Output (written to the output folder, by default ``outputs`` next to this script)
------
Fig1_workflow.png, Fig2_scope_map.png, Fig3_locations_ports.png, Fig4_shipping.png,
Fig5_npv_carbon_intensity.png      600 dpi at 16 cm wide

Usage
-----
    python redraw_main_figures.py path/to/AP_IRA_Model [output folder]

Needs matplotlib, numpy, pandas, openpyxl, pillow and, for Figs. 2 and 3, geopandas.
"""
import contextlib
import io
import math
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib import font_manager as fm
from matplotlib.font_manager import FontProperties
from matplotlib.lines import Line2D
from matplotlib.patches import Circle, FancyBboxPatch, Patch, Rectangle
from matplotlib.textpath import TextToPath
from matplotlib.ticker import FuncFormatter
from PIL import Image

PRINT_W = 16.0 / 2.54            # printed width of every figure in the manuscript, inches
DPI = 600
_have = {f.name for f in fm.fontManager.ttflist}
FONT = [f for f in ["Arial", "Liberation Sans", "DejaVu Sans"] if f in _have]   # Liberation Sans has the metrics of Arial
STYLE = {"font.family": FONT, "font.size": 9, "axes.titlesize": 9, "axes.labelsize": 9, "legend.fontsize": 8,
         "xtick.labelsize": 7, "ytick.labelsize": 7, "axes.titlelocation": "left", "axes.linewidth": 0.6,
         "patch.linewidth": 0.6, "hatch.linewidth": 0.5, "xtick.major.size": 3.0, "ytick.major.size": 3.0,
         "xtick.major.width": 0.6, "ytick.major.width": 0.6, "legend.frameon": False, "mathtext.default": "regular",
         "savefig.bbox": "standard", "pdf.fonttype": 42}
YEAR_COLORS = {2030: "tab:blue", 2040: "tab:orange"}
YEAR_ALPHA = 0.72
EU_LIMIT = 3.38                   # EU carbon-intensity threshold, kgCO2/kgH2-eq


def style():
    matplotlib.rcParams.update(matplotlib.rcParamsDefault)
    matplotlib.rcParams.update(STYLE)


def load_script(path, name):
    """Run a script of the model folder without its main(), and return its namespace."""
    ns = {"__name__": name, "__file__": str(path)}
    exec(compile(Path(path).read_text(encoding="utf8"), str(path), "exec"), ns)
    return ns


def country_outlines(model_dir, g):
    """Natural Earth 1:10m country outlines kept in the model folder; else whatever the map script finds."""
    z = Path(model_dir) / ".data" / "ne_10m_admin_0_countries.zip"
    if z.exists():
        import geopandas as gpd
        world = gpd.read_file(f"zip://{z}")
        return world.set_crs(epsg=4326) if world.crs is None else world.to_crs(epsg=4326)
    return g["load_country_boundaries"]()


# =============================================================================
# Figs. 4 and 5: box plots from the saved quantile summaries
# =============================================================================

def qbar(ax, y, s, color, height, hatched=False, lw_whisk=0.7, lw_box=0.6, lw_med=1.2):
    """One horizontal box: whiskers whisker_low..whisker_high, box q25..q75, black median line."""
    lo, q25, q50, q75, hi = (float(s[k]) for k in ["whisker_low", "q25", "q50", "q75", "whisker_high"])
    cap = height * 0.75
    ls = (0, (2.5, 1.5)) if hatched else "-"
    ax.plot([lo, hi], [y, y], color=color, lw=lw_whisk, ls=ls, alpha=0.95, zorder=2, solid_capstyle="butt")
    for x in (lo, hi):
        ax.plot([x, x], [y - cap / 2, y + cap / 2], color=color, lw=lw_whisk, zorder=2)
    ax.add_patch(Rectangle((q25, y - height / 2), q75 - q25, height, facecolor="white" if hatched else color, edgecolor=color,
                           lw=lw_box, hatch="//////" if hatched else None, alpha=0.90 if hatched else YEAR_ALPHA, zorder=3))
    ax.plot([q50, q50], [y - height / 2, y + height / 2], color="black", lw=lw_med, alpha=0.9, zorder=4, solid_capstyle="butt")


def year_handles():
    return [Patch(facecolor=YEAR_COLORS[2030], edgecolor=YEAR_COLORS[2030], alpha=YEAR_ALPHA, label="2030 (upper bar)"),
            Patch(facecolor=YEAR_COLORS[2040], edgecolor=YEAR_COLORS[2040], alpha=YEAR_ALPHA, label="2040 (lower bar)"),
            Line2D([0], [0], color="black", lw=1.2, label="Median (q50)")]


def draw_fig4(model_dir):
    """Shipping cost and emissions: boxes 25th to 75th percentile, whiskers minimum and maximum across the export ports."""
    ship = pd.read_csv(Path(model_dir) / "shipping_bau_country_quantile_summary_usd_cost.csv")
    order = ship[(ship.metric == "shipping_cost_usd_per_t") & (ship.year == 2030)].sort_values("q50", ascending=False).country.tolist()
    ports = ship.groupby("country").unique_ports.max()
    style()
    fig, axes = plt.subplots(1, 2, figsize=(PRINT_W, 3.75), sharey=True, layout="constrained")
    ypos = np.arange(len(order), dtype=float)
    specs = [("shipping_cost_usd_per_t", r"Shipping cost (USD/tNH$_3$)"), ("shipping_emissions_tco2_per_tnh3", r"Shipping emissions (tCO$_2$/tNH$_3$)")]
    for ax, (metric, xlabel) in zip(axes, specs):
        for i, c in enumerate(order):
            for year, off in [(2030, -0.16), (2040, +0.16)]:
                qbar(ax, ypos[i] + off, ship[(ship.country == c) & (ship.year == year) & (ship.metric == metric)].iloc[0], YEAR_COLORS[year], 0.23)
        ax.set_xlabel(xlabel); ax.grid(True, axis="x", alpha=0.25, lw=0.5); ax.set_axisbelow(True); ax.tick_params(axis="y", length=0)
    axes[0].set_xlim(0, 100); axes[1].set_xlim(0, 0.14); axes[1].set_xticks([0, 0.02, 0.04, 0.06, 0.08, 0.10, 0.12, 0.14])
    axes[0].set_yticks(ypos); axes[0].set_yticklabels([f"{c} ({int(ports[c])})" for c in order]); axes[0].set_ylim(len(order) - 0.45, -0.55)
    fig.legend(handles=year_handles(), loc="outside lower center", ncols=3, frameon=False)
    return fig


def draw_fig5(model_dir):
    """NPV and total carbon intensity: boxes 25th to 75th percentile, whiskers 10th and 90th percentiles of 4,000 runs."""
    npv = pd.read_csv(Path(model_dir) / "npv_ci_country_quantile_summary_eligible_only.csv")
    pathways = [("gray", "Grey ammonia"), ("blue", "Blue ammonia"), ("green", "Green ammonia")]
    countries = {k: npv[npv.pathway_key == k].sort_values("country_order").country.drop_duplicates().tolist() for k, _ in pathways}
    slot_in = {"gray": 0.255, "blue": 0.175, "green": 0.175}          # height per country: the grey row carries four bars per country
    heights = [slot_in[k] * len(countries[k]) for k, _ in pathways]

    def stat(k, country, year, metric):
        return npv[(npv.pathway_key == k) & (npv.country == country) & (npv.year == year) & (npv.metric == metric)].iloc[0]

    style()
    fig = plt.figure(figsize=(PRINT_W, sum(heights) + 1.42), layout="constrained")
    gs = fig.add_gridspec(3, 2, height_ratios=heights)
    axes = np.empty((3, 2), dtype=object)
    for r in range(3):
        for c in range(2):
            axes[r, c] = fig.add_subplot(gs[r, c], sharex=axes[0, c] if r else None, sharey=axes[r, 0] if c else None)
    for r, (k, label) in enumerate(pathways):
        ypos = np.arange(len(countries[k]), dtype=float)
        for c, metric in enumerate(["npv", "total_ci"]):
            ax = axes[r, c]
            for i, country in enumerate(countries[k]):
                if k == "gray" and metric == "npv":   # 2030, 2040 with carbon costs, then 2030, 2040 without (hatched)
                    sp = (0.92 - 0.22) / 3
                    bars = [(2030, "npv", False), (2040, "npv", False), (2030, "npv_without_carbon_effect", True), (2040, "npv_without_carbon_effect", True)]
                    for j, (year, m_, hat) in enumerate(bars):
                        qbar(ax, ypos[i] + (j - 1.5) * sp, stat(k, country, year, m_), YEAR_COLORS[year], 0.22 * (0.85 if hat else 1.0), hatched=hat)
                else:
                    for year, off in [(2030, -0.15), (2040, +0.15)]:
                        qbar(ax, ypos[i] + off, stat(k, country, year, metric), YEAR_COLORS[year], 0.22)
            ax.grid(True, axis="x", alpha=0.25, lw=0.5); ax.set_axisbelow(True); ax.tick_params(axis="y", length=0)
            if metric == "total_ci":
                ax.axvline(EU_LIMIT, color="green", ls="--", lw=1.1, alpha=0.9, zorder=5); ax.tick_params(axis="y", labelleft=False)
            else:
                ax.set_yticks(ypos); ax.set_yticklabels(countries[k]); ax.set_title(label)
            ax.set_ylim(len(countries[k]) - 0.42, -0.58)
            if r < 2:
                ax.tick_params(axis="x", labelbottom=False)
    axes[0, 0].set_xlim(-250, 100); axes[0, 1].set_xlim(0, 15); axes[0, 1].set_xticks([0, 3, 6, 9, 12, 15])
    axes[2, 0].set_xlabel(r"NPV (USD/tNH$_3$)"); axes[2, 1].set_xlabel(r"Total carbon intensity (kgCO$_2$/kgH$_2$-eq)")
    handles = year_handles() + [Patch(facecolor="white", edgecolor="0.25", hatch="//////", lw=0.6, label="NPV without carbon costs"),
                                Line2D([0], [0], color="green", ls="--", lw=1.1, label=f"EU threshold ({EU_LIMIT})")]
    fig.legend(handles=handles, loc="outside lower center", ncols=3, frameon=False, columnspacing=1.6, handlelength=2.2)
    return fig


# =============================================================================
# Fig. 3: one map per country, drawn with the functions of the model's map script
# =============================================================================

# (ISO3, port name) -> (x, y, horizontal anchor, vertical anchor, leader line) in panel fractions:
# names the automatic placement cannot keep clear of other names or markers
PORT_LABEL_POSITIONS = {("GBR", "Dover Harbor"): (0.565, 0.106, "left", "center", False),
                        ("GBR", "Folkestone Harbour"): (0.285, 0.03, "right", "bottom", True),
                        ("EGY", "Nuwaybi'"): (0.968, 0.515, "right", "top", True),
                        ("SAU", "Duba Bulk Plant Tanker Terminal"): (0.02, 0.23, "left", "bottom", True)}


def draw_fig3(model_dir, aspect=1.45, ncols=3):
    g = load_script(Path(model_dir) / "generate_country_locations_ports_grid_map_v12.py", "fig3_script")
    gap_x, gap_y, title_h, edge = 0.09, 0.06, 0.20, 0.02
    W = (PRINT_W - 2 * edge - (ncols - 1) * gap_x) / ncols          # panel width, inches
    H = W / aspect
    g.update(dict(TITLE_FONTSIZE=9.0, TITLE_PAD=3, PORT_LABEL_FONTSIZE=7.0, PORT_LABEL_WRAP_CHARS=16, PORT_LABEL_BOX_LINEWIDTH=0.3,
                  LOCATION_POINT_SIZE=9, PORT_POINT_SIZE=12, LOCATION_EDGE_WIDTH=0.3, PORT_EDGE_WIDTH=0.3, CONNECTION_LINEWIDTH=0.4,
                  COUNTRY_BORDER_LINEWIDTH=0.5, PANEL_BOX_LINEWIDTH=0.5, INSET_HEIGHT_FRAC=0.36, INSET_WIDTH_FRAC=0.36 / aspect,
                  INSET_BORDER_LINEWIDTH=0.4, INSET_COUNTRY_BORDER_LINEWIDTH=0.4, INSET_ZOOM_BOX_LINEWIDTH=0.45))
    ttp = TextToPath()

    def est(text_value, anchor_x, anchor_y, ha, va, fontsize):       # label box in panel fractions from font metrics and the panel size
        prop = FontProperties(family=FONT, size=fontsize)
        lines = str(text_value).splitlines() or [str(text_value)]
        w = (max(ttp.get_text_width_height_descent(l, prop, False)[0] for l in lines) + 0.3 * fontsize + 2.0) / (W * 72)
        h = (len(lines) * 1.2 * fontsize + 0.3 * fontsize + 2.0) / (H * 72)
        left = anchor_x if ha == "left" else anchor_x - w if ha == "right" else anchor_x - w / 2
        bottom = anchor_y if va == "bottom" else anchor_y - h if va == "top" else anchor_y - h / 2
        return float(left), float(bottom), float(left + w), float(bottom + h)
    g["estimate_label_bbox_axes"] = est

    def focus_pair_bounds(country_df):       # the script's zoom on the site-port system, for a panel `aspect` times wider than tall
        xs = pd.concat([country_df["lon"], country_df["port_lon"]]).astype(float).dropna()
        ys = pd.concat([country_df["lat"], country_df["port_lat"]]).astype(float).dropna()
        xmin, xmax, ymin, ymax = xs.min(), xs.max(), ys.min(), ys.max()
        span = max(ymax - ymin, (xmax - xmin) / aspect, g["MIN_PANEL_SPAN_DEG"])
        span += 2 * max(span * g["PANEL_PADDING_FRAC"], 0.10)
        xm, ym = (xmin + xmax) / 2, (ymin + ymax) / 2
        return xm - aspect * span / 2, xm + aspect * span / 2, ym - span / 2, ym + span / 2
    g["focus_pair_bounds"] = focus_pair_bounds

    auto_layout = g["choose_port_label_layout"]
    state = {"leaders": []}

    def layout(port_row, label, country_df, ports_df, main_bounds, placed_label_bboxes=None):
        key = (state["iso3"], str(port_row.get("port_name", "")).strip())
        if key in PORT_LABEL_POSITIONS:
            x, y, ha, va, leader = PORT_LABEL_POSITIONS[key]
            box = est(label, x, y, ha, va, 7.0)
            if leader:
                px, py = g["axes_xy_from_data"](float(port_row["port_lon"]), float(port_row["port_lat"]), main_bounds)
                start = (min(max(px, box[0]), box[2]), min(max(py, box[1]), box[3]))
                state["leaders"].append((start, (float(port_row["port_lon"]), float(port_row["port_lat"]))))
            return dict(ax=x, ay=y, ha=ha, va=va, bbox=box, border_touch=False, red_overlap=0)
        return auto_layout(port_row, label, country_df, ports_df, main_bounds, placed_label_bboxes=placed_label_bboxes)
    g["choose_port_label_layout"] = layout

    with contextlib.redirect_stdout(io.StringIO()):
        records = g["load_country_list"](g["locate_country_list"](g["PROJECT_DIR"], g["COUNTRY_LIST_PATH"]))
        pts, usable = g["load_all_country_ports"](g["RESULTS_ROOT"], records)
        geom = g["build_country_geometry_lookup"](country_outlines(model_dir, g), usable)
    n = len(usable); nrows = math.ceil(n / ncols)
    pitch = H + title_h + gap_y
    FH = nrows * pitch + edge
    style()
    fig = plt.figure(figsize=(PRINT_W, FH))
    noop = lambda *a, **k: None
    for i, rec in enumerate(usable):
        r, c = divmod(i, ncols)
        ax = fig.add_axes([(edge + c * (W + gap_x)) / PRINT_W, 1 - ((r + 1) * pitch - gap_y) / FH, W / PRINT_W, H / FH])
        ax.set_box_aspect = noop                         # the script forces square panels; these panels are wide

        def inset(rect, _make=ax.inset_axes):
            ia = _make(rect); ia.set_box_aspect = noop; return ia
        ax.inset_axes = inset
        state["iso3"] = rec["iso3"].upper(); state["leaders"] = []
        cdf = pts.loc[pts["iso3"].astype(str).str.upper() == rec["iso3"].upper()].copy()
        with contextlib.redirect_stdout(io.StringIO()):
            g["plot_one_country_panel"](ax, rec, cdf, geom.get(g["record_key"](rec)))
        for start, port in state["leaders"]:             # leader drawn behind the markers
            ax.annotate("", xy=port, xycoords="data", xytext=start, textcoords=ax.transAxes, zorder=4.5,
                        arrowprops=dict(arrowstyle="-", color=g["PORT_COLOR"], lw=0.5, alpha=0.85, shrinkA=0, shrinkB=0))
        for a in [ax] + list(ax.child_axes):
            a.set_xlabel(""); a.set_ylabel("")
    handles = [Line2D([0], [0], marker="o", color="none", markerfacecolor=g["LOCATION_COLOR"], markeredgecolor="black", markeredgewidth=0.3, markersize=4.5, label="Production site"),
               Line2D([0], [0], marker="s", color="none", markerfacecolor=g["PORT_COLOR"], markeredgecolor="black", markeredgewidth=0.3, markersize=4.8, label="Nearest export port"),
               Line2D([0], [0], color=g["CONNECTION_COLOR"], lw=0.8, ls="--", label="Site-to-port link (straight line)")]
    r, c = divmod(n, ncols)
    lx = (edge + c * (W + gap_x) + 0.25) / PRINT_W; ly = 1 - (r * pitch + title_h + H / 2) / FH
    fig.legend(handles=handles, loc="center left", bbox_to_anchor=(lx, ly), frameon=False, fontsize=8, handlelength=2.0, labelspacing=0.7)
    return fig


# =============================================================================
# Fig. 2: world map with one small map per country, drawn with the functions of the model's map script
# =============================================================================

TITLE_WRAP = {"United States of America (USA)": "United States of\nAmerica (USA)", "United Arab Emirates (ARE)": "United Arab\nEmirates (ARE)"}


def text_w_in(s, size):
    prop = FontProperties(family=FONT, size=size)
    return max(TextToPath().get_text_width_height_descent(l, prop, False)[0] for l in s.split("\n")) / 72


def draw_fig2(model_dir):
    g = load_script(Path(model_dir) / "generate_renewable_locations_shipping_map_v17.py", "fig2_script")
    g.update(dict(CALLOUT_TITLE_FONTSIZE=8.0, CALLOUT_POINT_SIZE=7, CALLOUT_COUNTRY_BORDER_LINEWIDTH=0.5, CALLOUT_BOX_LINEWIDTH=0.4,
                  CALLOUT_CONNECTOR_LINEWIDTH=0.4, CALLOUT_CONNECTOR_ALPHA=0.8, SELECTED_BORDER_LINEWIDTH=0.7, SELECTED_HATCH_LINEWIDTH=0.3))
    with contextlib.redirect_stdout(io.StringIO()):
        clp = g["locate_country_list"](g["PROJECT_DIR"], g["RESULTS_ROOT"], g["COUNTRY_LIST_PATH"])
        recs = g["load_country_list"](clp)
        pts = g["load_all_selected_locations"](g["RESULTS_ROOT"], clp)
        lanes, land, _ = g["load_shipping_background"](g["PROJECT_DIR"])
        sel = g["build_selected_country_boundaries"](country_outlines(model_dir, g), recs)
        extent = g["combined_map_extent"](lanes, land)
        groups = g["assign_callout_sides"](sel, extent)
    name = lambda r: f"{r['selected_country_name']} ({r['selected_iso3']})"
    # ---- layout in inches: side columns over the full height, top and bottom rows over the world map
    FW, side_w, edge = PRINT_W, 1.05, 0.03
    cx0, cx1 = edge + side_w + 0.06, FW - edge - side_w - 0.06          # centre column
    mx0, mx1 = cx0 + 0.36, cx1 - 0.10                                   # world map
    mw = mx1 - mx0; mh = mw * (extent[3] - extent[2]) / (extent[1] - extent[0])
    band_h, t_h = 0.95, 0.17                                            # height of a row of small maps and of a one-line name
    gap_b, gap_t = 0.30, 0.12
    FH = edge + band_h + gap_b + mh + gap_t + band_h + edge
    my0 = edge + band_h + gap_b
    style(); plt.rcParams["axes.titlelocation"] = "center"
    fig = plt.figure(figsize=(FW, FH))
    ax = fig.add_axes([mx0 / FW, my0 / FH, mw / FW, mh / FH])
    land.boundary.plot(ax=ax, linewidth=0.35, alpha=0.65, color="#5DA5DA", zorder=1)
    lanes.plot(ax=ax, linewidth=0.25, alpha=0.18, color="0.70", zorder=2)
    with plt.rc_context({"hatch.linewidth": g["SELECTED_HATCH_LINEWIDTH"]}):
        sel.plot(ax=ax, facecolor="none", edgecolor=g["SELECTED_HATCH_COLOR"], linewidth=0.0,
                 hatch=g["build_hatch_pattern"](g["SELECTED_HATCH_CHAR"], g["SELECTED_HATCH_DENSITY"]), zorder=9)
    sel.boundary.plot(ax=ax, linewidth=g["SELECTED_BORDER_LINEWIDTH"], color=g["SELECTED_BORDER_COLOR"], zorder=12)
    ax.set_xlim(extent[0], extent[1]); ax.set_ylim(extent[2], extent[3]); ax.set_aspect("equal", adjustable="box")
    ax.set_xticks(range(-150, 151, 50)); ax.set_yticks(range(-75, 76, 25))
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, p: "0°" if v == 0 else f"{abs(int(v))}°{'E' if v > 0 else 'W'}"))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, p: "0°" if v == 0 else f"{abs(int(v))}°{'N' if v > 0 else 'S'}"))
    ax.set_xlabel(""); ax.set_ylabel(""); ax.set_title("")
    # ---- rectangles of the small maps
    rects = {}

    def row(recs_, y0, title_below):
        need = [text_w_in(name(r), 8) + 0.14 for r in recs_]
        spare = (cx1 - cx0 - sum(need)) / len(recs_)
        x = cx0
        for r, n_ in zip(recs_, need):
            w = n_ + spare
            rects[r["selected_iso3"]] = [(x + 0.04) / FW, (y0 + (t_h if title_below else 0)) / FH, (w - 0.08) / FW, (band_h - t_h) / FH]
            x += w
    row(groups["top"], FH - edge - band_h, False); row(groups["bottom"], edge, True)

    def column(recs_, x0):
        extra = {r["selected_iso3"]: (0.125 if name(r) in TITLE_WRAP else 0.0) for r in recs_}
        slot = (FH - 2 * edge - sum(extra.values())) / len(recs_)
        y = FH - edge
        for r in recs_:
            h = slot + extra[r["selected_iso3"]]
            rects[r["selected_iso3"]] = [x0 / FW, (y - h + 0.04) / FH, side_w / FW, (h - 0.04 - t_h - extra[r["selected_iso3"]]) / FH]
            y -= h
    column(groups["left"], edge); column(groups["right"], FW - edge - side_w)
    with contextlib.redirect_stdout(io.StringIO()):
        for side in ["left", "right", "top", "bottom"]:
            for r in groups[side]:
                ca = g["plot_country_callout"](fig, ax, r, rects[r["selected_iso3"]], pts)
                ca.set_xlabel(""); ca.set_ylabel("")
                t = TITLE_WRAP.get(ca.get_title(), ca.get_title())
                if side == "bottom":                    # the connector arrives at the top edge, so the name goes underneath
                    ca.set_title(""); ca.text(0.5, -0.045, t, transform=ca.transAxes, ha="center", va="top", fontsize=8)
                else:
                    ca.set_title(t, fontsize=8, pad=2.5, linespacing=1.0)
    for a in fig.artists:                               # connectors behind the axes, so that tick labels mask them where they cross
        a.set_zorder(-1)
    ax.patch.set_visible(False)
    for t in ax.get_xticklabels() + ax.get_yticklabels():
        t.set_bbox(dict(facecolor="white", edgecolor="none", pad=0.6))
    handles = [Line2D([0], [0], marker="o", color="none", markerfacecolor="red", markeredgecolor="black", markeredgewidth=0.3, markersize=3.2, label="Production site"),
               Patch(facecolor="white", edgecolor=g["SELECTED_BORDER_COLOR"], hatch="//////", lw=0.6, label="Partner country")]
    ax.legend(handles=handles, loc="lower left", bbox_to_anchor=(0.012, 0.115), fontsize=7, frameon=True, framealpha=0.9, facecolor="white",
              edgecolor="none", borderpad=0.3, handlelength=1.3, labelspacing=0.35, handletextpad=0.5)
    return fig


# =============================================================================
# Fig. 1: workflow diagram
# =============================================================================

INPUTS = [   # (title, entries, step the group feeds)
    ("1. Batch / shared inputs", ["Country list", "User settings / scenarios", "Shipping lanes", "Port / public datasets", "Required country workbooks"], "S1"),
    ("2. Geospatial / technical inputs", ["Country boundary", "Renewable resource data", "CAPEX case / year", "Port candidate databases", "Land-use / exclusion constraints", "Ammonia pipeline assumptions"], "S2"),
    ("3. Shipping / logistics inputs", ["Origin / destination ports", "Shipping lanes / canal routes", "Analysis year", "Decarbonisation scenario", "Canal tolls", "Shipping emissions assumptions"], "S4"),
    ("4. Country data for ammonia model inputs", ["Electricity mix data", "Labour cost data", "Natural gas price data", "Carbon price data", "Natural gas emissions data"], "S5"),
    ("5. DCF / simulation variable inputs", ["CAPEX inputs", "Financial inputs", "Engineering inputs", "Market inputs", "Policy inputs", "Electricity requirements", "Natural gas requirements", "Optimisation + R&D outputs", "Site logistics + shipping"], "S6"),
]
FIG1_ROWS = {   # boxes of each step, in page order; None marks the three ammonia plants of step 6
    "s2a": ["Country boundary /\ncandidate cells", "Renewable resource\nscreening", "Techno-economic\nassumptions", "Land-use / exclusion\nconstraints"],
    "s2b": ["Ranked\ncandidate sites", "Pareto front /\nbi-objective ranking", "Delivered ammonia\ncost + port distance", "Nearest\nexport ports"],
    "s3": ["Ranked\ncandidate\nsites", "Match to\nnearest\nexport ports", "Resolve /\nselect\nexport ports", "Consolidate\ninto final\nport list", "Final\nexport-port\nlist"],
    "s4": ["Origin export\nport +\ndestination port", "Shortest\nfeasible\nroutes", "Distance\n(nm)", "Cost per\ntonne of\nammonia", "Emissions\nper tonne\nof ammonia"],
    "s5": ["Electricity\nmix", "Labour\ncosts", "Natural\ngas", "Carbon price\ndata", "Site logistics\n& shipping", "Top location\ndataset"],
    "s6": ["Uncertain\ninputs", "Monte Carlo\nsampling", "Evaluate\nselected top\nlocations", None, "NPV / cost /\nemissions\nassessment"],
    "s7": ["NPV\nresults", "Location\nresults", "Carbon-intensity\noutputs", "NPV parameter\neffects"],
}


def draw_fig1():
    style()
    Wp = PRINT_W * 72.0                       # all coordinates below are in points; y runs downwards
    H0 = 900.0
    fig = plt.figure(figsize=(PRINT_W, H0 / 72)); fig.set_dpi(100)
    ax = fig.add_axes([0, 0, 1, 1]); ax.axis("off"); ax.set_xlim(0, Wp); ax.set_ylim(H0, 0)
    ttp = TextToPath()
    LS = 1.08

    def tw(s, size=7, weight="normal", st="normal"):
        return ttp.get_text_width_height_descent(s, FontProperties(family=FONT, size=size, weight=weight, style=st), False)[0]

    def wrap(s, maxw, size=7, weight="normal", st="normal"):
        out = []
        for para in s.split("\n"):
            line = ""
            for word in para.split(" "):
                trial = (line + " " + word).strip()
                if not line or tw(trial, size, weight, st) <= maxw:
                    line = trial
                else:
                    out.append(line); line = word
            out.append(line)
        return "\n".join(out)

    def lh(size):                             # line pitch used for box heights
        return size * 1.16

    def th(s, size):
        return len(s.split("\n")) * lh(size)

    def txt(x, y, s, size=7, weight="normal", st="normal", ha="left", va="top", color="black", rot=0, z=6):
        return ax.text(x, y, s, fontsize=size, fontweight=weight, fontstyle=st, ha=ha, va=va, color=color, rotation=rot, linespacing=LS,
                       zorder=z, multialignment="center" if ha == "center" else "left")

    def box(x, y, w, h, fc="white", ec="black", lw=0.8, r=4.0, z=2, ls="-"):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={r}", fc=fc, ec=ec, lw=lw, zorder=z, linestyle=ls, mutation_aspect=1))

    def arrow(x0, y0, x1, y1, lw=0.8, z=4):
        ax.annotate("", xy=(x1, y1), xytext=(x0, y0), zorder=z, arrowprops=dict(arrowstyle="-|>", lw=lw, color="black", shrinkA=0, shrinkB=0, mutation_scale=6.5))

    # ------------------------------------------------------------------ geometry
    m = 2.0; in_w = 118.0; lane_in = 12.0; lane_loop = 16.0
    ix0 = m; ix1 = ix0 + in_w
    fx0 = ix1 + lane_in; fx1 = Wp - m - lane_loop          # flow column
    inset = 4.5                                             # step boxes sit inside the grey model panels
    sx0, sx1 = fx0 + inset, fx1 - inset; sw = sx1 - sx0
    pad = 3.8; chip_px, chip_py = 2.8, 2.2
    PANEL_HEAD = lh(8) + 3.4; GAP = 3.5

    def chip_wh(s, size=7):
        return max(tw(l, size) for l in s.split("\n")) + 2 * chip_px, th(s, size) + 2 * chip_py

    def chip(x, y, w, h, s, dashed=False, size=7, note=None):
        box(x, y, w, h, fc="white", ec="0.25", lw=0.6, r=3.0, z=3, ls=(0, (3, 2)) if dashed else "-")
        if note:
            hm = th(s, size); hn = th(note, size)
            txt(x + w / 2, y + (h - hm - hn) / 2, s, size, ha="center")
            txt(x + w / 2, y + (h - hm - hn) / 2 + hm, note, size, st="italic", ha="center")
        else:
            txt(x + w / 2, y + h / 2, s, size, ha="center", va="center")

    def chip_row(y, items, arrows=1, dashed=(), notes=None):
        """items: box texts in page order; arrows = 1 (left to right), -1 (right to left) or 0 (none)."""
        notes = notes or {}
        sizes = [chip_wh(s + ("\n" + notes[i] if i in notes else "")) for i, s in enumerate(items)]
        h = max(hh for _, hh in sizes); total = sum(w for w, _ in sizes); n = len(items)
        avail = sw - 2 * pad
        gap = (avail - total) / (n - 1) if n > 1 else 0
        assert gap >= (6.5 if arrows else 3), f"row too wide: {items}"
        gap = min(gap, 26 if arrows else 10)
        x = sx0 + pad + (avail - total - gap * (n - 1)) / 2
        pos = []
        for i, (s, (w, _)) in enumerate(zip(items, sizes)):
            chip(x, y, w, h, s, dashed=i in dashed, note=notes.get(i)); pos.append((x, x + w)); x += w + gap
        for i in range(n - 1):
            if arrows == 1:
                arrow(pos[i][1] + 1.2, y + h / 2, pos[i + 1][0] - 1.2, y + h / 2)
            elif arrows == -1:
                arrow(pos[i + 1][0] - 1.2, y + h / 2, pos[i][1] + 1.2, y + h / 2)
        return y + h, pos, h

    def lead_lines(label, text, avail, lsize=7):
        """Bold label followed by italic text, as one line or two balanced lines no wider than avail."""
        lw_ = tw(label + " ", lsize, "bold"); words = text.split(" ")
        if lw_ + tw(text, 7, st="italic") <= avail:
            return lw_, [text]
        best = None
        for k in range(1, len(words)):
            a, b = " ".join(words[:k]), " ".join(words[k:])
            wa, wb = lw_ + tw(a, 7, st="italic"), tw(b, 7, st="italic")
            if wa <= avail and wb <= avail and (best is None or abs(wa - wb) < best[0]):
                best = (abs(wa - wb), a, b)
        assert best, "text needs more than two lines: " + text
        return lw_, [best[1], best[2]]

    def strip(y, entries):
        """Shaded output strip; entries = [(bold label, italic text), ...], one or two centred lines each."""
        avail = sw - 2 * pad - 10; rows = []
        for label, text in entries:
            lw_, lines = lead_lines(label, text, avail)
            rows.append((label, lw_, lines[0])); rows += [(None, 0, l) for l in lines[1:]]
        h = len(rows) * lh(7) + 2 * 2.2
        box(sx0 + pad, y, sw - 2 * pad, h, fc="0.955", ec="0.25", lw=0.6, r=3.0, z=3)
        for k, (label, lw_, line) in enumerate(rows):
            yy = y + 2.2 + k * lh(7); w1 = lw_ + tw(line, 7, st="italic"); x = sx0 + sw / 2 - w1 / 2
            if label:
                txt(x, yy, label, 7, "bold")
            txt(x + lw_, yy, line, 7, st="italic")
        return y + h

    steps = {}

    def step(y, key, num, title, body):
        ty = y + pad
        tx = sx0 + pad + (17.5 if num else 0)
        if title:
            t = wrap(title, sx1 - pad - tx, 8, "bold"); txt(tx, ty + (1.6 if num else 0), t, 8, "bold")
            if num:
                ax.add_patch(Circle((sx0 + pad + 6.3, ty + 6.3), 6.3, fc="black", ec="black", lw=0, zorder=5))
                txt(sx0 + pad + 6.3, ty + 6.3, str(num), 7.5, "bold", ha="center", va="center", color="white", z=7)
            cy = body(ty + max(th(t, 8) + 1.6, 12.6) + 2.6)
        else:
            cy = body(ty)
        h = cy + pad - y
        box(sx0, y, sw, h, lw=0.9, r=5.0)
        steps[key] = (y, y + h)
        return y + h

    def lead_para(y, label, text, lsize=8):
        x0 = sx0 + pad
        lw_ = tw(label + " ", lsize, "bold"); first = wrap(text, sx1 - pad - x0 - lw_, 7, st="italic").split("\n")
        lines = [first[0]] + (wrap(" ".join(first[1:]), sx1 - pad - x0, 7, st="italic").split("\n") if len(first) > 1 else [])
        txt(x0, y - (lsize - 7) * 0.9, label, lsize, "bold"); txt(x0 + lw_, y, lines[0], 7, st="italic")
        for k, l in enumerate(lines[1:], 1):
            txt(x0, y + k * lh(7), l, 7, st="italic")
        return y + len(lines) * lh(7)

    def panel(y_top, y_bot, label):
        box(fx0, y_top, fx1 - fx0, y_bot - y_top, fc="0.90", ec="none", lw=0, r=6.0, z=1)
        txt(fx0 + inset + 1, y_top + 2.4, label, 8, "bold")

    # ------------------------------------------------------------------ flow column
    y = m
    txt((fx0 + fx1) / 2, y, "Model flow", 9, "bold", ha="center"); txt((ix0 + ix1) / 2, y, "Inputs", 9, "bold", ha="center")
    y += lh(9) + 2.5; y_first = y
    y = step(y, "P0", None, None, lambda yy: lead_para(yy + 0.8, "Policy / regulatory overlay:", "RED III, CBAM and ETS compliance are applied as policy overlays affecting system-level economic and emissions results.")) + GAP

    def s1(yy):
        t = wrap("Initialise the workflow for one country using the shared inputs.", sx1 - 2 * pad - 17.5 - sx0, 7, st="italic")
        txt(sx0 + pad + 17.5, yy, t, 7, st="italic")
        return yy + th(t, 7)
    y = step(y, "S1", 1, "Batch setup and shared inputs", lambda yy: s1(yy - 2.2)) + GAP
    p_top = y; y += PANEL_HEAD                                  # Model 1

    def s2(yy):
        yb, pos1, _ = chip_row(yy, FIG1_ROWS["s2a"])
        y2 = yb + 6.5
        yb2, pos2, _ = chip_row(y2, FIG1_ROWS["s2b"], arrows=-1)
        xa = (max(pos1[-1][0], pos2[-1][0]) + min(pos1[-1][1], pos2[-1][1])) / 2
        arrow(xa, yb + 0.8, xa, y2 - 0.8)
        return strip(yb2 + 3.5, [("Outputs:", "ranked top locations + associated nearest export ports")])
    y = step(y, "S2", 2, "Location model: country siting, screening & bi-objective ranking", s2) + GAP

    def s3(yy):
        yb, _, _ = chip_row(yy, FIG1_ROWS["s3"])
        return strip(yb + 3.5, [("Output A:", "final export-port list for top locations (Model 2 port input)"), ("Output B:", "top locations for in-depth analysis")])
    y = step(y, "S3", 3, "Shortlisting, port matching and canonicalisation", s3) + inset
    panel(p_top, y, "Model 1: Location model"); y += GAP
    p_top = y; y += PANEL_HEAD                                  # Model 2

    def s4(yy):
        yb, _, _ = chip_row(yy, FIG1_ROWS["s4"])
        return strip(yb + 3.5, [("Outputs:", "route metrics for final port list (distance, cost, emissions)")])
    y = step(y, "S4", 4, "Shipping route model", s4) + inset
    panel(p_top, y, "Model 2: Shipping model"); y += GAP

    def s5(yy):
        yb, _, _ = chip_row(yy, FIG1_ROWS["s5"], arrows=0, dashed=(4, 5), notes={4: "(from Model 2)", 5: "(from Model 1)"})
        return strip(yb + 3.5, [("Outputs:", "country-specific ammonia model inputs for selected top locations")])
    y = step(y, "S5", 5, "Country-specific input preparation for the ammonia model", s5) + GAP
    p_top = y; y += PANEL_HEAD                                  # Model 3

    def s6(yy):
        items = FIG1_ROWS["s6"]
        trio = ["AP SMR", "AP CCS", "AP AEC"]; tw_ = max(tw(s) for s in trio) + 2 * chip_px; t_h = lh(7) + 2 * 1.3; tg = 1.6
        sizes = [chip_wh(s) if s else (tw_, 3 * t_h + 2 * tg) for s in items]
        h = max(hh for _, hh in sizes); total = sum(w for w, _ in sizes); avail = sw - 2 * pad
        gap = min((avail - total) / 4, 26); assert gap >= 7.0
        x = sx0 + pad + (avail - total - 4 * gap) / 2; pos = []
        for s, (w, hh) in zip(items, sizes):
            if s:
                chip(x, yy + (h - hh) / 2, w, hh, s)
            else:
                for k, t_ in enumerate(trio):
                    chip(x, yy + k * (t_h + tg), w, t_h, t_)
            pos.append((x, x + w)); x += w + gap
        for i in range(4):
            arrow(pos[i][1] + 1.2, yy + h / 2, pos[i + 1][0] - 1.2, yy + h / 2)
        return strip(yy + h + 3.5, [("Outputs:", "costs, emissions, performance and NPV by pathway and top location")])
    y = step(y, "S6", 6, "Probabilistic simulation / stochastic DCF engine", s6) + inset
    panel(p_top, y, "Model 3: Ammonia techno-economic / NPV model"); y += GAP
    y = step(y, "S7", 7, "Final outputs per country", lambda yy: chip_row(yy, FIG1_ROWS["s7"], arrows=0)[0])
    y_flow_end = y
    # ------------------------------------------------------------------ inputs column, each box beside the step it feeds
    prev_bottom = y_first - GAP
    for title, bullets, target in INPUTS:
        t = wrap(title, in_w - 2 * pad, 8, "bold")
        lines = [wrap(b, in_w - 2 * pad - 8, 7) for b in bullets]
        h = pad + th(t, 8) + 2.2 + sum(th(l, 7) + 0.9 for l in lines) + pad - 0.9
        s_top, s_bot = steps[target]
        top = y_first if target == "S1" else max(prev_bottom + GAP, (s_top + s_bot) / 2 - h / 2)
        box(ix0, top, in_w, h, lw=0.9, r=5.0)
        txt(ix0 + pad, top + pad, t, 8, "bold")
        yy = top + pad + th(t, 8) + 2.2
        for l in lines:
            txt(ix0 + pad + 1, yy, "\u2022", 7); txt(ix0 + pad + 8, yy, l, 7); yy += th(l, 7) + 0.9
        ya = min(max((s_top + s_bot) / 2, top + 8), top + h - 8)
        ya = min(max(ya, s_top + 8), s_bot - 8)
        arrow(ix1, ya, sx0, ya, lw=0.9)
        prev_bottom = top + h
    y_end = max(y_flow_end, prev_bottom)
    # ------------------------------------------------------------------ loop back to step 1 for the next country
    xl = fx1 + 5.0; y7 = sum(steps["S7"]) / 2; y1 = sum(steps["S1"]) / 2
    ax.plot([sx1, xl, xl], [y7, y7, y1], color="black", lw=0.9, zorder=4, solid_joinstyle="miter")
    arrow(xl, y1, sx1, y1, lw=0.9)
    txt(xl + 2.2, (y7 + y1) / 2, "Repeated for each country", 7, ha="left", va="center", rot=90)
    H = y_end + m
    fig.set_size_inches(PRINT_W, H / 72); ax.set_ylim(H, 0)
    return fig


# =============================================================================

def save(fig, path, grey=False):
    fig.savefig(path, dpi=DPI)
    sizes = sorted({round(t.get_fontsize(), 1) for t in fig.findobj(matplotlib.text.Text) if t.get_text().strip()})
    plt.close(fig)
    if grey:                                  # the workflow diagram has no colour
        Image.open(path).convert("L").save(path, dpi=(DPI, DPI))
    w, h = Image.open(path).size
    print(f"{Path(path).name}: {w} x {h} px ({w / DPI * 2.54:.1f} x {h / DPI * 2.54:.1f} cm at {DPI} dpi); text sizes {sizes} pt")


def main(model_dir, out_dir):
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    save(draw_fig1(), out_dir / "Fig1_workflow.png", grey=True)
    save(draw_fig2(model_dir), out_dir / "Fig2_scope_map.png")
    save(draw_fig3(model_dir), out_dir / "Fig3_locations_ports.png")
    save(draw_fig4(model_dir), out_dir / "Fig4_shipping.png")
    save(draw_fig5(model_dir), out_dir / "Fig5_npv_carbon_intensity.png")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: python redraw_main_figures.py path/to/AP_IRA_Model [output folder]")
    main(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else Path(__file__).resolve().parent / "outputs")
