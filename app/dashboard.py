"""Streamlit dashboard: a live view of the triage database.

Run:  streamlit run app/dashboard.py        then open http://localhost:8501
(In Docker it starts with `docker compose up`, next to the API.)
"""
import sys
from pathlib import Path

# `streamlit run app/dashboard.py` only puts the app/ folder on Python's import path, so
# `import app...` would fail. Add the project root so the dashboard works however it's started.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import altair as alt  # noqa: E402  (imports after the path fix, on purpose)
import streamlit as st  # noqa: E402

from app import config  # noqa: E402
from app.dashboard_data import (PRETTY, accuracy, kpis, latest, load_tickets,  # noqa: E402
                                team_counts, urgency_counts)

LABELS = ROOT / "data" / "sample_tickets.jsonl"
BAR_COLOR = "#2a78d6"     # one series -> one color for every bar
LABEL_COLOR = "#7a7974"   # values are text, so they use a neutral ink, not the bar color

st.set_page_config(page_title="AI Ticket Triage", layout="wide")


@st.cache_data(ttl=10)  # re-read the database at most every 10 seconds
def get_tickets(db_path: str):
    return load_tickets(db_path)


def bar_chart(data, category: str, label_by: dict | None = None, keep_order: bool = False):
    """Horizontal bars with the value written at the end of each bar."""
    data = data.copy()
    data["label"] = data[category].map(lambda v: label_by[v]) if label_by is not None else data[category]
    sort = list(data["label"]) if keep_order else "-x"
    y = alt.Y("label:N", sort=sort, title=None,
              axis=alt.Axis(labelLimit=200, labelFontSize=13, ticks=False, domain=False))
    x = alt.X("tickets:Q", title=None, axis=None)
    bars = alt.Chart(data).mark_bar(color=BAR_COLOR, cornerRadiusEnd=4, height={"band": 0.7}).encode(
        y=y, x=x, tooltip=[alt.Tooltip("label:N", title=category.capitalize()),
                           alt.Tooltip("tickets:Q", title="Tickets")])
    values = bars.mark_text(align="left", dx=5, fontSize=13, color=LABEL_COLOR).encode(text="tickets:Q")
    return (bars + values).properties(height=38 * len(data) + 10)


st.title("AI Ticket Triage")

df = get_tickets(config.DATABASE_PATH)
if df.empty:
    st.info("No triaged tickets yet. Run the batch job to fill the database:\n\n"
            "`python -m app.batch data/sample_tickets.jsonl`")
    st.stop()

k = kpis(df)
st.caption(f"Live view of `{config.DATABASE_PATH}` · model: {', '.join(k['models'])} · refreshes every 10 s")

c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Tickets routed", k["tickets"])
c2.metric("High urgency", f"{k['high']} ({k['high_share']:.0%})")
c3.metric("Sent to human review", k["human_review"])
c4.metric("Median triage time", f"{k['median_seconds']:.1f} s" if k["median_seconds"] is not None else "–")
c5.metric("Est. cost per 1,000 tickets", f"${k['cost_per_1000']:.2f}" if k["cost_per_1000"] is not None else "–",
          help="Paid-tier token prices from app/compare.py; the free tier costs nothing.")

left, right = st.columns(2)
with left:
    st.subheader("Tickets per team")
    teams = team_counts(df)
    st.altair_chart(bar_chart(teams, "team", label_by=PRETTY), width="stretch")
with right:
    st.subheader("Tickets by final urgency")
    st.altair_chart(bar_chart(urgency_counts(df), "urgency", label_by=PRETTY, keep_order=True), width="stretch")
    st.caption("Final urgency = the LLM's answer after the business rules.")

acc = accuracy(df, LABELS)
if acc:
    st.subheader("Accuracy against the labelled tickets")
    a1, a2, a3 = st.columns(3)
    a1.metric("Category accuracy", f"{acc['category']:.0%}")
    a2.metric("Urgency accuracy", f"{acc['urgency']:.0%}")
    a3.metric("High-urgency tickets caught", f"{acc['high_caught']} / {acc['high_total']}")
    st.caption(f"Based on {acc['evaluated']} tickets that have a correct answer in `data/sample_tickets.jsonl`.")

st.subheader("Latest tickets")
st.dataframe(latest(df), hide_index=True, width="stretch")