"""Charts: Matplotlib figures rendered to in-memory PNGs and embedded as data URIs."""
import base64, io
import matplotlib
matplotlib.use("Agg")  # no display needed on a server
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator

INK, MUTED, GRID = "#1b1f3b", "#667085", "#e4e7f1"
STAGE_COLORS = {"saved": "#64748b", "applied": "#3b82f6", "interview": "#8b5cf6", "offer": "#10b981", "closed": "#94a3b8"}
TYPE_COLORS = {"Job": "#4f46e5", "Scholarship": "#0ea5e9", "Grant": "#10b981", "Visa": "#f59e0b", "School": "#ec4899", "Other": "#64748b"}


def _uri(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight", facecolor="white")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def _tidy(ax):
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=MUTED, length=0, labelsize=9)


def pipeline(stage_counts):
    if not sum(n for _, n, _ in stage_counts):
        return None
    fig = Figure(figsize=(6.2, 3.0))
    ax = fig.subplots()
    labels = [l for l, _, _ in stage_counts][::-1]
    vals = [n for _, n, _ in stage_counts][::-1]
    cols = [STAGE_COLORS[s] for _, _, s in stage_counts][::-1]
    bars = ax.barh(labels, vals, color=cols, height=0.62)
    ax.bar_label(bars, padding=4, color=INK, fontsize=10, fontweight="bold")
    ax.xaxis.set_visible(False)
    ax.set_xlim(0, max(vals) * 1.15)
    _tidy(ax)
    ax.spines["bottom"].set_visible(False)
    return _uri(fig)


def type_donut(type_counts):
    total = sum(n for _, n in type_counts)
    if not total:
        return None
    fig = Figure(figsize=(5.2, 3.0))
    ax = fig.subplots()
    ax.pie([n for _, n in type_counts], colors=[TYPE_COLORS.get(t, "#64748b") for t, _ in type_counts],
           startangle=90, counterclock=False, wedgeprops=dict(width=0.38, edgecolor="white", linewidth=2))
    ax.text(0, 0.06, str(total), ha="center", va="center", fontsize=22, fontweight="bold", color=INK)
    ax.text(0, -0.2, "total", ha="center", va="center", fontsize=9, color=MUTED)
    ax.legend([f"{t}  {n}" for t, n in type_counts], loc="center left", bbox_to_anchor=(1.0, 0.5), frameon=False,
              fontsize=10, labelcolor=INK)
    return _uri(fig)


def monthly(months):
    if not sum(n for _, n in months):
        return None
    fig = Figure(figsize=(6.2, 3.0))
    ax = fig.subplots()
    labels, vals = [m for m, _ in months], [n for _, n in months]
    bars = ax.bar(labels, vals, color="#6d5df0", width=0.55)
    ax.bar_label(bars, padding=3, color=INK, fontsize=10, fontweight="bold")
    ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    ax.yaxis.grid(True, color=GRID)
    ax.set_axisbelow(True)
    ax.set_ylim(0, max(vals) * 1.2)
    _tidy(ax)
    return _uri(fig)
