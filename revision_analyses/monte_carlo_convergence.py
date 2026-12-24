"""Monte Carlo convergence diagnostics for the ammonia trade model.

Supplementary Information, Section S7.1 (Reviewer 1, comment 2).

Input
-----
The run-level results of the model, ``npv_ci_run_level_values_eligible_only.csv``:
one row per country, pathway, year and simulation (4,000 simulations per case),
with the columns country, year, simulation, pathway_key (gray / blue / green),
npv and total_ci_kgco2_per_kgh2eq.

Output (written to the output folder, by default ``outputs`` next to this script)
------
FigS7_1_monte_carlo_convergence.png   running median and running IQR of NPV
TableS7_1_convergence_summary.csv     diagnostics by pathway and year
TableS7_2_unresolved_comparisons.csv  statistical ties between countries and between pathways
TableS7_3_convergence_by_case.csv     median, confidence interval and diagnostics for each case
convergence_headline_numbers.txt      the numbers quoted in the text of Section S7.1

Usage
-----
    python monte_carlo_convergence.py path/to/npv_ci_run_level_values_eligible_only.csv [output folder]

Methods
-------
* Confidence intervals of the median and of the other percentiles: distribution-free,
  from order statistics (ranks from the binomial distribution), 95% level.
* Running statistics: median and interquartile range recomputed on the first n runs,
  for every n from 100 to 4,000, runs ordered by simulation index (the random seed).
* Split-sample tests: first 2,000 runs against last 2,000 runs, Mood's median test and
  the two-sample Kolmogorov-Smirnov test.
* Differences between cases: paired bootstrap that resamples the simulation indices
  jointly for all cases (10,000 resamples), because run i uses seed i in every case.
  Two cases are ordered when the 95% interval of the difference between their medians
  excludes zero, and are a statistical tie when it includes zero.
All random numbers are seeded, so the script returns the same values on every run.
"""
import sys
from itertools import combinations
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D
from scipy import stats

N = 4000  # runs per case
B = 2000  # bootstrap resamples for single cases
B_PAIRED = 10000  # resamples of the paired bootstrap, drawn in blocks of B
PATHS = ["gray", "blue", "green"]
LABEL = {"gray": "Grey", "blue": "Blue", "green": "Green"}
YEARS = (2030, 2040)
THRESHOLD = 3.38  # kgCO2e/kgH2-eq, EU low-carbon threshold used in the paper
SHORT = {"United States of America": "United States"}
MINUS = "\u2212"


def f(v, d=2):
    """Format a number with a true minus sign."""
    return f"{v:.{d}f}".replace("-", MINUS)


def cn(country):
    return SHORT.get(country, country)


def quantile_ci(x, q, conf=0.95):
    """Distribution-free confidence interval of quantile q from order statistics."""
    xs = np.sort(x)
    n = len(xs)
    a = (1 - conf) / 2
    lo = max(int(stats.binom.ppf(a, n, q)), 1)
    hi = min(int(stats.binom.ppf(1 - a, n, q)) + 1, n)
    return xs[lo - 1], xs[hi - 1]


def load(path):
    cols = ["country", "year", "simulation", "pathway_key", "npv", "total_ci_kgco2_per_kgh2eq"]
    raw = pd.read_csv(path, usecols=cols)
    npv, ci = {}, {}
    for (p, y, c), g in raw.groupby(["pathway_key", "year", "country"]):
        g = g.sort_values("simulation")
        if not (g.simulation.to_numpy() == np.arange(N)).all():
            raise ValueError(f"{c}, {p}, {y}: expected simulations 0 to {N - 1}")
        npv[(p, int(y), c)] = g.npv.to_numpy(float)
        ci[(p, int(y), c)] = g.total_ci_kgco2_per_kgh2eq.to_numpy(float)
    return npv, ci


def per_case(npv, ci):
    rng = np.random.default_rng(20261223)
    rows = []
    for key in sorted(npv, key=lambda k: (PATHS.index(k[0]), k[1], k[2])):
        p, y, c = key
        x = npv[key]
        med = np.median(x)
        p10, p25, p75, p90 = np.percentile(x, [10, 25, 75, 90])
        lo, hi = quantile_ci(x, 0.5)
        xb = x[rng.integers(0, N, size=(B, N))]
        med_b = np.median(xb, axis=1)
        iqr_n = {n: np.subtract(*np.percentile(x[:n], [75, 25])) for n in (2000, 3000, N)}
        sd_n = {n: x[:n].std(ddof=1) for n in (2000, 3000, N)}
        batches = [np.median(x[i:i + 1000]) for i in range(0, N, 1000)]
        clo, chi = quantile_ci(ci[key], 0.5)
        row = dict(pathway=p, year=y, country=c, median=med, med_lo=lo, med_hi=hi, med_hw=(hi - lo) / 2,
                   med_hw_boot=np.subtract(*np.percentile(med_b, [97.5, 2.5])) / 2,
                   p10=p10, p25=p25, p75=p75, p90=p90, iqr=iqr_n[N], sd=sd_n[N],
                   d_med_2000=np.median(x[:2000]) - med, d_med_3000=np.median(x[:3000]) - med,
                   d_iqr_2000_pct=100 * (iqr_n[2000] / iqr_n[N] - 1), d_iqr_3000_pct=100 * (iqr_n[3000] / iqr_n[N] - 1),
                   d_sd_2000_pct=100 * (sd_n[2000] / sd_n[N] - 1), d_sd_3000_pct=100 * (sd_n[3000] / sd_n[N] - 1),
                   batch_range=max(batches) - min(batches),
                   mood_p=stats.median_test(x[:2000], x[2000:])[1], ks_p=stats.ks_2samp(x[:2000], x[2000:]).pvalue,
                   ci_median=np.median(ci[key]), ci_lo=clo, ci_hi=chi, ci_hw=(chi - clo) / 2)
        for q in (10, 25, 75, 90):
            qlo, qhi = quantile_ci(x, q / 100)
            row[f"hw_p{q}"] = (qhi - qlo) / 2
        rows.append(row)
    return pd.DataFrame(rows)


def running(npv, n0=100):
    ns = np.arange(n0, N + 1)
    out = {}
    for key, x in npv.items():
        q = np.array([np.percentile(x[:n], [25, 50, 75]) for n in ns])
        med, iqr = q[:, 1], q[:, 2] - q[:, 0]
        out[key] = dict(med_dev=med - med[-1], iqr_pct=100 * (iqr / iqr[-1] - 1))
    return ns, out


def comparisons(npv):
    """Paired-bootstrap intervals for differences of medians between countries and between pathways."""
    rng = np.random.default_rng(20261224)
    med = {k: float(np.median(v)) for k, v in npv.items()}
    medb = {k: np.empty(B_PAIRED) for k in npv}
    for block in range(B_PAIRED // B):
        idx = rng.integers(0, N, size=(B, N))
        for k, v in npv.items():
            medb[k][block * B:(block + 1) * B] = np.median(v[idx], axis=1)

    def diff(a, b):
        lo, hi = np.percentile(medb[a] - medb[b], [2.5, 97.5])
        return med[a] - med[b], lo, hi

    country_rows, lead_gap = [], []
    for p in PATHS:
        for y in YEARS:
            ks = sorted([k for k in npv if k[0] == p and k[1] == y], key=lambda k: -med[k])
            lead_gap.append(med[ks[3]] - med[ks[4]])
            for i, j in combinations(range(len(ks)), 2):
                d, lo, hi = diff(ks[i], ks[j])
                country_rows.append(dict(pathway=p, year=y, higher=ks[i][2], lower=ks[j][2], rank_gap=j - i, diff=d, lo=lo, hi=hi, ordered=lo > 0))
    gas = sorted({k[2] for k in npv if k[0] == "gray"})
    path_rows = []
    for y in YEARS:
        for c in gas:
            order = sorted(PATHS, key=lambda p: -med[(p, y, c)])
            for i, j in combinations(range(3), 2):
                d, lo, hi = diff((order[i], y, c), (order[j], y, c))
                path_rows.append(dict(year=y, country=c, first=order[i], second=order[j], rank_pair=f"{i + 1}-{j + 1}", diff=d, lo=lo, hi=hi, ordered=lo > 0))
    cors = []
    for p in PATHS:
        for y in YEARS:
            ks = [k for k in npv if k[0] == p and k[1] == y]
            m = np.corrcoef(np.vstack([npv[k] for k in ks]))
            cors += list(m[np.triu_indices(len(ks), 1)])
    return pd.DataFrame(country_rows), pd.DataFrame(path_rows), np.array(lead_gap), np.array(cors)


def draw(ns, run, path, start=500):
    plt.rcParams.update({
        "font.family": "sans-serif", "font.sans-serif": ["Arial", "Liberation Sans", "DejaVu Sans"], "mathtext.default": "regular",
        "font.size": 10, "axes.labelsize": 10, "axes.titlesize": 10, "legend.fontsize": 9, "xtick.labelsize": 8, "ytick.labelsize": 8,
        "axes.linewidth": 0.6, "xtick.major.width": 0.6, "ytick.major.width": 0.6, "xtick.major.size": 3, "ytick.major.size": 3,
        "axes.spines.top": False, "axes.spines.right": False, "legend.frameon": False, "savefig.dpi": 400, "savefig.bbox": "tight",
    })
    m = ns >= start
    style = {2030: dict(color="#1F4E79", ls="-"), 2040: dict(color="#C8500A", ls=(0, (4, 2)))}
    rows = [("med_dev", "Deviation of running\nmedian (USD/tNH$_3$)", (-6, 6), [-6, -3, 0, 3, 6]),
            ("iqr_pct", "Deviation of running\nIQR (%)", (-10, 10), [-10, -5, 0, 5, 10])]
    fig, axes = plt.subplots(2, 3, figsize=(6.18, 4.3), sharex=True, sharey="row", layout="constrained")
    letters = iter("abcdef")
    for r, (stat, ylab, ylim, yticks) in enumerate(rows):
        for c, p in enumerate(PATHS):
            ax = axes[r, c]
            keys = sorted(k for k in run if k[0] == p)
            for k in keys:
                ax.plot(ns[m], run[k][stat][m], lw=0.7, alpha=0.8, zorder=3, **style[k[1]])
            ax.set_ylim(*ylim)
            ax.set_yticks(yticks)
            ax.set_xlim(start - 120, N + 120)
            ax.set_xticks([1000, 2000, 3000, 4000])
            ax.grid(axis="y", color="#D9D9D9", lw=0.5, zorder=0)
            ax.set_axisbelow(True)
            if r == 0:
                ax.set_title(f"{LABEL[p]} ({len(keys) // 2} countries)", loc="center")
            if c == 0:
                ax.set_ylabel(ylab)
            if r == 1 and c == 1:
                ax.set_xlabel("Monte Carlo runs")
            ax.text(-0.02, 1.03, next(letters), transform=ax.transAxes, fontsize=11, fontweight="bold", ha="right", va="bottom")
    handles = [Line2D([0], [0], lw=1.2, **style[y]) for y in YEARS]
    fig.legend(handles, [str(y) for y in YEARS], loc="outside lower center", ncols=2, handlelength=2.6, columnspacing=2.5)
    fig.savefig(path)
    plt.close(fig)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    src = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parent / "outputs"
    out.mkdir(parents=True, exist_ok=True)

    npv, ci = load(src)
    T = per_case(npv, ci)
    ns, run = running(npv)
    CP, PP, lead_gap, cors = comparisons(npv)
    adj = CP[CP.rank_gap == 1]

    def worst(n_from, stat):
        m = ns >= n_from
        return max(np.abs(run[k][stat][m]).max() for k in run)

    # ---- Table S7.1: by pathway and year
    head1 = ["Pathway and year", "Cases", "IQR of NPV (USD/tNH₃)", "Half-width of the 95% confidence interval of the median (USD/tNH₃)",
             "Largest deviation of the median at 2,000; 3,000 runs (USD/tNH₃)", "Largest deviation of the IQR at 2,000; 3,000 runs (%)",
             "Cases rejected by a split-sample test at 5%"]
    groups = [(f"{LABEL[p]}, {y}", T[(T.pathway == p) & (T.year == y)]) for p in PATHS for y in YEARS] + [("All cases", T)]
    t1 = [[name, str(len(g)), f"{f(g.iqr.min(), 1)} to {f(g.iqr.max(), 1)}", f"{f(g.med_hw.min())} to {f(g.med_hw.max())}",
           f"{f(g.d_med_2000.abs().max())}; {f(g.d_med_3000.abs().max())}", f"{f(g.d_iqr_2000_pct.abs().max())}; {f(g.d_iqr_3000_pct.abs().max())}",
           f"{int(((g.mood_p < 0.05) | (g.ks_p < 0.05)).sum())} of {len(g)}"] for name, g in groups]
    pd.DataFrame(t1, columns=head1).to_csv(out / "TableS7_1_convergence_summary.csv", index=False)

    # ---- Table S7.2: statistical ties
    head2 = ["Comparison", "Year", "Higher median", "Lower median", "Difference of medians (USD/tNH₃)", "95% interval of the difference (USD/tNH₃)"]
    t2 = [[f"Countries, {LABEL[r.pathway].lower()} ammonia", str(r.year), cn(r.higher), cn(r.lower), f(r.diff), f"{f(r.lo)} to {f(r.hi)}"]
          for r in CP[~CP.ordered].itertuples()]
    t2 += [[f"Pathways, {cn(r.country)}", str(r.year), LABEL[r.first], LABEL[r.second], f(r.diff), f"{f(r.lo)} to {f(r.hi)}"]
           for r in PP[~PP.ordered].sort_values(["year", "country", "rank_pair"]).itertuples()]
    pd.DataFrame(t2, columns=head2).to_csv(out / "TableS7_2_unresolved_comparisons.csv", index=False)

    # ---- Table S7.3: every case
    t3 = T.assign(country=T.country.map(cn), pathway=T.pathway.map(LABEL), _o=T.pathway.map(PATHS.index))
    t3 = t3.sort_values(["_o", "year", "median"], ascending=[True, True, False]).drop(columns="_o")
    t3.to_csv(out / "TableS7_3_convergence_by_case.csv", index=False, float_format="%.5f")

    draw(ns, run, out / "FigS7_1_monte_carlo_convergence.png")

    # ---- numbers quoted in the text
    gb, gr = T[T.pathway != "green"], T[T.pathway == "green"]
    hw_adj = (adj.hi - adj.lo) / 2
    lead = PP[PP.rank_pair == "1-2"]
    g40 = lead[(lead.year == 2040) & (lead["first"] == "green")]
    one_side = (T.ci_hi < THRESHOLD) | (T.ci_lo > THRESHOLD)
    pct_iqr = 100 * T.med_hw / T.iqr
    exp_batch = 2.0588 * 2 * T.med_hw / 1.959964  # expected range of four independent batch medians
    lag = max(abs(np.corrcoef(v[:-k], v[k:])[0, 1]) for v in npv.values() for k in (1, 100, 1000))
    lo_rank, hi_rank = int(stats.binom.ppf(0.025, N, 0.5)), int(stats.binom.ppf(0.975, N, 0.5)) + 1
    lines = [
        f"cases: {len(T)} (grey {int((T.pathway == 'gray').sum())}, blue {int((T.pathway == 'blue').sum())}, green {int((T.pathway == 'green').sum())})",
        f"running median, largest deviation from 2,000 runs on: {f(worst(2000, 'med_dev'))} USD/tNH3; from 2,500 runs on: {f(worst(2500, 'med_dev'))}",
        f"median at 3,000 runs against 4,000: median case {f(T.d_med_3000.abs().median())}, largest {f(T.d_med_3000.abs().max())} USD/tNH3",
        f"running IQR, largest deviation from 2,000 runs on: {f(worst(2000, 'iqr_pct'))} %",
        f"at 3,000 runs: IQR within {f(T.d_iqr_3000_pct.abs().max())} %, standard deviation within {f(T.d_sd_3000_pct.abs().max())} %",
        f"IQR of NPV: green {f(gr.iqr.min(), 1)} to {f(gr.iqr.max(), 1)}; grey and blue {f(gb.iqr.min(), 1)} to {f(gb.iqr.max(), 1)} USD/tNH3",
        f"order-statistic ranks of the 95% interval of the median: {lo_rank} and {hi_rank}",
        f"half-width of the 95% interval of the median: {f(T.med_hw.min())} to {f(T.med_hw.max())}, median case {f(T.med_hw.median())} USD/tNH3",
        f"half-width as a share of the IQR: {f(pct_iqr.min(), 1)} to {f(pct_iqr.max(), 1)} %",
        f"bootstrap half-width: {f(T.med_hw_boot.min())} to {f(T.med_hw_boot.max())} USD/tNH3",
        "half-width of other percentiles: " + "; ".join(f"P{q} {f(T[f'hw_p{q}'].min())} to {f(T[f'hw_p{q}'].max())}" for q in (25, 75, 10, 90)),
        f"highest upper confidence limit of a median: {f(T.med_hi.max(), 1)} USD/tNH3; medians with the upper limit below zero: {int((T.med_hi < 0).sum())}",
        f"split-sample tests rejecting at 5%: Mood {int((T.mood_p < 0.05).sum())}, KS {int((T.ks_p < 0.05).sum())}; smallest p-values {f(T.mood_p.min())} and {f(T.ks_p.min())}",
        f"range of four 1,000-run batch medians: median case {f(T.batch_range.median())}; expected for independent batches {f(exp_batch.median())} USD/tNH3",
        f"largest absolute serial correlation at lags 1, 100, 1,000: {lag:.3f}",
        f"correlation of NPV between countries: minimum {cors.min():.3f}, median {np.median(cors):.2f}",
        f"paired interval of adjacent countries, half-width: median pair {f(hw_adj.median())}, widest {f(hw_adj.max())} USD/tNH3",
        f"country pairs: {len(CP)}; ordered at 95%: {int(CP.ordered.sum())}; statistical ties: {int((~CP.ordered).sum())}, all adjacent: {bool((CP[~CP.ordered].rank_gap == 1).all())}, largest gap {f(CP[~CP.ordered]['diff'].max())}",
        "ordered pairs with a lower limit below 0.05: " + "; ".join(f"{cn(r.higher)} and {cn(r.lower)}, {LABEL[r.pathway].lower()} {r.year}: {f(r.diff)} ({f(r.lo)} to {f(r.hi)})" for r in CP[CP.ordered & (CP.lo < 0.05)].itertuples()),
        f"fourth to fifth country in each ranking: {f(lead_gap.min())} to {f(lead_gap.max())} USD/tNH3",
        f"pathway pairs: {len(PP)}; ordered: {int(PP.ordered.sum())}; statistical ties: {int((~PP.ordered).sum())}, largest gap {f(PP[~PP.ordered]['diff'].max())}; leading pathway ordered ahead of the second in {int(lead.ordered.sum())} of {len(lead)}",
        "leading pathways in a statistical tie: " + "; ".join(f"{cn(r.country)} {r.year} ({LABEL[r.first]} and {LABEL[r.second]})" for r in lead[~lead.ordered].itertuples()),
        f"green lead in 2040 ({', '.join(cn(c) for c in g40.country)}): {f(g40['diff'].min())} to {f(g40['diff'].max())} USD/tNH3, all ordered: {bool(g40.ordered.all())}",
        "carbon intensity, half-width of the 95% interval of the median: " + "; ".join(f"{LABEL[p].lower()} {T[T.pathway == p].ci_hw.min():.4f} to {T[T.pathway == p].ci_hw.max():.4f}" for p in PATHS),
        f"cases with the whole carbon-intensity interval on one side of {THRESHOLD}: {int(one_side.sum())} of {len(T)}",
    ] + [f"exception: {LABEL[r.pathway]} {cn(r.country)} {r.year}: median {r.ci_median:.4f}, interval {r.ci_lo:.4f} to {r.ci_hi:.4f}" for r in T[~one_side].itertuples()]
    (out / "convergence_headline_numbers.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\nwritten to {out}")


if __name__ == "__main__":
    main()
