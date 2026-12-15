"""Calendar heatmap of text coverage, 1 January 2023 to 31 December 2025.

    python src/run_text_pipeline.py coverage-calendar

One panel per source group (news, official, Telegram, Reddit, Musk/Trump) and one row of
panels per year: each cell is a day, coloured by the number of scored BTC/ETH texts
(log scale), white when there is none. Days without any text are listed in
coverage_gaps.csv, with the length of each run of empty days, so gaps are visible
instead of hidden in a daily average.

Outputs, in data/processed/text/sentiment-v2/:
  coverage_daily.csv   texts per day and source group
  coverage_gaps.csv    runs of consecutive days with no text, per source group
  charts/coverage_calendar.png and .svg
"""
import numpy as np
import pandas as pd

from . import config

DIR = config.ROOT / "data/processed/text/sentiment-v2"
GROUPS = {"news": ["news_official"], "official": ["official"], "telegram": ["telegram"],
          "reddit": ["reddit"], "musk_trump": ["musk_trump"]}
DAYS = pd.date_range("2023-01-01", "2025-12-31", freq="D")


def daily_counts(items):
    items = items[items.asset.isin(["BTC", "ETH", "crypto_general"])].drop_duplicates("doc_id")
    day = pd.to_datetime(items.published_at_utc, utc=True, format="ISO8601").dt.tz_localize(None).dt.floor("D")
    out = pd.DataFrame(index=DAYS)
    for name, sources in GROUPS.items():
        out[name] = day[items.source_group.isin(sources)].value_counts().reindex(DAYS, fill_value=0)
    out["all"] = out.sum(axis=1)
    out.index.name = "date_utc"
    return out


def gaps(counts):
    rows = []
    for name in counts.columns:
        empty = counts[name] == 0
        run_id = (empty != empty.shift()).cumsum()
        for _, g in counts[empty].groupby(run_id[empty]):
            rows.append(dict(source_group=name, first_day=g.index[0].date(), last_day=g.index[-1].date(),
                             n_days=len(g)))
    return pd.DataFrame(rows, columns=["source_group", "first_day", "last_day", "n_days"])


def chart(counts, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LogNorm
    names = list(GROUPS)
    years = [2023, 2024, 2025]
    fig, axes = plt.subplots(len(names), len(years), figsize=(15, 1.6 * len(names) + 1), constrained_layout=True)
    cmap = plt.get_cmap("viridis").copy()
    cmap.set_bad("white")
    for i, name in enumerate(names):
        vmax = max(counts[name].max(), 1)
        for j, year in enumerate(years):
            ax = axes[i, j]
            s = counts.loc[str(year), name]
            week = ((s.index - pd.Timestamp(f"{year}-01-01")).days + pd.Timestamp(f"{year}-01-01").dayofweek) // 7
            grid = np.full((7, 54), np.nan)
            grid[s.index.dayofweek, week] = s.values
            im = ax.imshow(np.where(grid > 0, grid, np.nan), aspect="auto", cmap=cmap,
                           norm=LogNorm(vmin=1, vmax=vmax), interpolation="none")
            ax.imshow(np.where(grid == 0, 1, np.nan), aspect="auto", cmap="Reds", vmin=0, vmax=3,
                      interpolation="none")
            ax.set_yticks([0, 3, 6], ["Mon", "Thu", "Sun"], fontsize=7)
            ax.set_xticks([])
            n_empty = int((s == 0).sum())
            ax.set_title(f"{name} {year}: {n_empty} days without text", fontsize=8)
            if j == len(years) - 1:
                fig.colorbar(im, ax=ax, fraction=0.03, pad=0.01).ax.tick_params(labelsize=7)
    fig.suptitle("Scored BTC/ETH texts per day (log scale; light red = no text that day)", fontsize=11)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path.with_suffix(".png"), dpi=200)
    fig.savefig(path.with_suffix(".svg"))
    plt.close(fig)


def main(argv=None):
    items = pd.read_csv(DIR / "sentiment_items.csv.gz", usecols=["doc_id", "asset", "source_group", "published_at_utc"])
    counts = daily_counts(items)
    counts.to_csv(DIR / "coverage_daily.csv")
    g = gaps(counts)
    g.to_csv(DIR / "coverage_gaps.csv", index=False)
    chart(counts, DIR / "charts" / "coverage_calendar")
    summary = pd.DataFrame({"days_with_text": (counts > 0).sum(), "longest_gap_days":
                            g.groupby("source_group").n_days.max()}).fillna(0).astype(int)
    print(f"{len(counts)} days\n{summary.to_string()}")
    print(f"-> {(DIR / 'charts' / 'coverage_calendar.png').relative_to(config.ROOT)}")
