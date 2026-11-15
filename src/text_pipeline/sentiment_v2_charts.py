"""
    python src/run_text_pipeline.py sentiment-v2-charts
"""
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from . import config

DIR = config.ROOT / "data/processed/text/sentiment-v2/effects"
OUT = DIR / "charts"
SURFACE, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3de"
BLUE, ORANGE = "#2a78d6", "#eb6834"
ROWS = [("reddit", "BTC"), ("reddit", "ETH"), ("telegram", "BTC"), ("telegram", "ETH"), ("news", "BTC"), ("news", "ETH")]
NAMES = {"reddit": "Reddit", "telegram": "Telegram", "news": "News"}


def style(ax):
    ax.set_facecolor(SURFACE)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=INK2, labelsize=9, length=0)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def effects_chart():
    e = pd.read_csv(DIR / "effects_dev.csv")
    e = e[e.test == "sentiment"]
    fig, axes = plt.subplots(1, 3, figsize=(10, 4.6), sharey=True, facecolor=SURFACE)
    labels = [f"{NAMES[s]} · {a}" for s, a in ROWS]
    for ax, h in zip(axes, [1, 4, 24]):
        style(ax)
        sub = e[e.horizon_h == h].set_index(["source", "asset"]).loc[ROWS]
        y = range(len(ROWS))[::-1]
        lo, hi = sub.effect_bp_per_sd - 1.96 * sub.se_bp, sub.effect_bp_per_sd + 1.96 * sub.se_bp
        ax.axvline(0, color=INK2, linewidth=1)
        ax.hlines(list(y), lo, hi, color=BLUE, linewidth=2)
        ax.plot(sub.effect_bp_per_sd, list(y), "o", color=BLUE, markersize=7,
                markeredgecolor=SURFACE, markeredgewidth=2)
        ax.set_title(f"Next {h} hour{'s' if h > 1 else ''}", color=INK, fontsize=11, loc="left")
        ax.set_xlabel("basis points", color=INK2, fontsize=9)
        lim = max(abs(lo).max(), abs(hi).max()) * 1.1
        ax.set_xlim(-lim, lim)
    axes[0].set_yticks(list(range(len(ROWS))[::-1]), labels, color=INK, fontsize=10)
    fig.suptitle("Sentiment does not predict BTC or ETH returns (2023–24)", x=0.02, ha="left",
                 color=INK, fontsize=14, fontweight="bold")
    fig.text(0.02, 0.885, "Change in future return per 1 standard deviation more positive sentiment, with 95% range. "
             "None stays significant after allowing for 18 tests.", color=INK2, fontsize=9.5)
    fig.text(0.02, 0.02, "Controls: past returns, hour of day, weekday. Source: project data, Binance hourly prices.",
             color=INK2, fontsize=8)
    fig.subplots_adjust(left=0.15, right=0.98, top=0.8, bottom=0.17, wspace=0.12)
    fig.savefig(OUT / "effects_2023_24.png", dpi=200, facecolor=SURFACE)
    plt.close(fig)


def comparison_chart():
    tables = {tag: pd.read_csv(DIR / f"effects_{tag}.csv").query("test == 'sentiment'")
              for tag in ("dev", "holdout2025")}
    fig, axes = plt.subplots(1, 3, figsize=(10, 4.8), sharey=True, facecolor=SURFACE)
    labels = [f"{NAMES[s]} · {a}" for s, a in ROWS]
    base = list(range(len(ROWS)))[::-1]
    for ax, h in zip(axes, [1, 4, 24]):
        style(ax)
        ax.axvline(0, color=INK2, linewidth=1)
        lim = 0
        for tag, color, shift, name in (("dev", BLUE, 0.17, "2023–24 (method fixed)"),
                                        ("holdout2025", ORANGE, -0.17, "2025 (tested once)")):
            sub = tables[tag][tables[tag].horizon_h == h].set_index(["source", "asset"]).loc[ROWS]
            lo, hi = sub.effect_bp_per_sd - 1.96 * sub.se_bp, sub.effect_bp_per_sd + 1.96 * sub.se_bp
            y = [b + shift for b in base]
            ax.hlines(y, lo, hi, color=color, linewidth=2)
            ax.plot(sub.effect_bp_per_sd, y, "o", color=color, markersize=6.5, markeredgecolor=SURFACE,
                    markeredgewidth=2, label=name)
            lim = max(lim, abs(lo).max(), abs(hi).max())
        ax.set_xlim(-lim * 1.1, lim * 1.1)
        ax.set_title(f"Next {h} hour{'s' if h > 1 else ''}", color=INK, fontsize=11, loc="left")
        ax.set_xlabel("basis points", color=INK2, fontsize=9)
    axes[0].set_yticks(base, labels, color=INK, fontsize=10)
    handles, names = axes[0].get_legend_handles_labels()
    fig.legend(handles, names, loc="upper right", bbox_to_anchor=(0.98, 0.97), frameon=False, ncol=2,
               fontsize=9.5, labelcolor=INK)
    fig.suptitle("2025 confirms it: no reliable effect", x=0.02, ha="left", color=INK, fontsize=14,
                 fontweight="bold")
    fig.text(0.02, 0.885, "Change in future return per 1 standard deviation more positive sentiment, with 95% range. "
             "In neither period does any test stay significant after allowing for 18 tests.", color=INK2, fontsize=9.5)
    fig.text(0.02, 0.02, "Controls: past returns, hour of day, weekday. Source: project data, Binance hourly prices.",
             color=INK2, fontsize=8)
    fig.subplots_adjust(left=0.15, right=0.98, top=0.8, bottom=0.16, wspace=0.12)
    fig.savefig(OUT / "effects_2023_24_vs_2025.png", dpi=200, facecolor=SURFACE)
    plt.close(fig)


def event_chart(tag="dev", period="2023–24", file="event_study_reddit_2023_24.png",
                title="Price moves first, Reddit mood follows (2023–24)"):
    e = pd.read_csv(DIR / f"event_study_{tag}.csv")
    n = pd.read_csv(DIR / f"event_counts_{tag}.csv").set_index(["source", "asset", "event"]).n_events
    e = e[e.source == "reddit"]
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.6), sharey=True, facecolor=SURFACE)
    for ax, asset in zip(axes, ["BTC", "ETH"]):
        style(ax)
        ax.grid(axis="y", color=GRID, linewidth=0.8)
        ax.axhline(0, color=INK2, linewidth=1)
        ax.axvline(0, color=INK2, linewidth=1, linestyle=(0, (3, 3)))
        for event, color, name in (("negative", ORANGE, "Negative spike"), ("positive", BLUE, "Positive spike")):
            d = e[(e.asset == asset) & (e.event == event)].sort_values("hour")
            ax.fill_between(d.hour, d.car_bp - 1.96 * d.se_bp, d.car_bp + 1.96 * d.se_bp, color=color, alpha=0.10,
                            linewidth=0)
            ax.plot(d.hour, d.car_bp, color=color, linewidth=2)
            ax.plot([], [], color=color, linewidth=2, label=name)
        ax.set_title(f"{asset}  ({n[('reddit', asset, 'positive')]} positive, {n[('reddit', asset, 'negative')]} negative spikes)",
                     color=INK, fontsize=11, loc="left")
        ax.set_xticks([-12, -6, 0, 6, 12, 18, 24])
        ax.set_xlabel("hours from the end of the spike hour", color=INK2, fontsize=9)
        ax.set_xlim(-12, 24)
        ax.text(0.4, 0.97, "spike", transform=ax.get_xaxis_transform(), color=INK2, fontsize=8.5, va="top")
    axes[0].set_ylabel("price vs. end of spike hour (basis points)", color=INK2, fontsize=9)
    handles, names = axes[0].get_legend_handles_labels()
    fig.legend(handles[::-1], names[::-1], loc="upper right", bbox_to_anchor=(0.98, 0.97), frameon=False, ncol=2,
               fontsize=9.5, labelcolor=INK)
    fig.suptitle(title, x=0.02, ha="left",
                 color=INK, fontsize=14, fontweight="bold")
    fig.text(0.02, 0.885, "Average price path around hours when Reddit sentiment was 2+ standard deviations above "
             "or below normal (at least 3 posts), with 95% range.", color=INK2, fontsize=9.5)
    fig.text(0.02, 0.02, f"Returns net of the {period} average hourly return. Source: project data, Binance hourly prices.",
             color=INK2, fontsize=8)
    fig.subplots_adjust(left=0.08, right=0.98, top=0.8, bottom=0.15, wspace=0.08)
    fig.savefig(OUT / file, dpi=200, facecolor=SURFACE)
    plt.close(fig)


def main(argv=None):
    OUT.mkdir(parents=True, exist_ok=True)
    plt.rcParams["font.family"] = "Helvetica"
    effects_chart()
    event_chart()
    comparison_chart()
    event_chart("holdout2025", "2025", "event_study_reddit_2025.png",
                "2025: ETH fell before negative spikes; BTC rose after positive ones")
    print(f"charts written to {OUT.relative_to(config.ROOT)}")
