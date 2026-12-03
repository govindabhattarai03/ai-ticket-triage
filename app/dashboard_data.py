"""Data for the dashboard: read the tickets table and compute the numbers it shows.

Kept separate from the Streamlit page (app/dashboard.py) so it can be unit-tested
without starting a web server.
"""
import json
import sqlite3
from pathlib import Path

import pandas as pd

from app.compare import PRICES_PER_MILLION
from app.store import MIGRATIONS

URGENCY_ORDER = ["high", "medium", "low"]


class _Pretty(dict):
    """'account_support' -> 'Account support', for labels shown to people."""

    def __missing__(self, key):
        return str(key).replace("_", " ").capitalize()


PRETTY = _Pretty()


def load_tickets(db_path: str) -> pd.DataFrame:
    """All routed tickets, one row each. Opened read-only: the dashboard never writes."""
    if db_path == ":memory:" or not Path(db_path).exists():
        return pd.DataFrame()   # nothing to show yet (an in-memory db lives in another process)
    uri = f"file:{Path(db_path).resolve().as_posix()}?mode=ro"
    with sqlite3.connect(uri, uri=True) as conn:
        df = pd.read_sql_query(
            "SELECT * FROM tickets WHERE status = 'routed' ORDER BY received_at DESC", conn
        )
    # A database created before stage 5 has no metric columns yet. The API adds them when it
    # starts (the migration in store.py), but the dashboard only reads, so it fills them in itself.
    for column in MIGRATIONS:
        if column not in df.columns:
            df[column] = None
    if not df.empty:
        df["rules_applied"] = df["rules_applied"].map(lambda s: json.loads(s) if s else [])
    return df


def kpis(df: pd.DataFrame) -> dict:
    """The headline numbers at the top of the page."""
    n = len(df)
    measured = df.dropna(subset=["latency_ms"]) if "latency_ms" in df else df.iloc[0:0]
    high = int((df["final_urgency"] == "high").sum()) if n else 0
    models = sorted(df["model"].dropna().unique()) if n else []
    cost = None
    if len(models) == 1 and models[0] in PRICES_PER_MILLION and len(measured):
        price_in, price_out = PRICES_PER_MILLION[models[0]]
        per_ticket = (measured["input_tokens"].mean() * price_in
                      + measured["output_tokens"].mean() * price_out) / 1_000_000
        cost = per_ticket * 1000
    return {
        "tickets": n,
        "high": high,
        "high_share": high / n if n else 0.0,
        "human_review": int(df["needs_human_review"].fillna(0).astype(int).sum()) if n else 0,
        "median_seconds": float(measured["latency_ms"].median()) / 1000 if len(measured) else None,
        "cost_per_1000": cost,
        "models": models,
    }


def team_counts(df: pd.DataFrame) -> pd.DataFrame:
    """Tickets per team, largest first (for the ranked bar chart)."""
    if df.empty:
        return pd.DataFrame(columns=["team", "tickets"])
    counts = df["team"].value_counts().rename_axis("team").reset_index(name="tickets")
    return counts.sort_values(["tickets", "team"], ascending=[False, True], ignore_index=True)


def urgency_counts(df: pd.DataFrame) -> pd.DataFrame:
    """Tickets per final urgency, in the natural order high -> medium -> low (zeros kept)."""
    counts = df["final_urgency"].value_counts() if not df.empty else pd.Series(dtype=int)
    return pd.DataFrame({"urgency": URGENCY_ORDER,
                         "tickets": [int(counts.get(u, 0)) for u in URGENCY_ORDER]})


def accuracy(df: pd.DataFrame, labels_path: Path) -> dict | None:
    """Compare tickets that have a correct answer in the labelled file (joined on id)."""
    if df.empty or not labels_path.exists():
        return None
    labels = pd.read_json(labels_path, lines=True)[["id", "expected_category", "expected_urgency"]]
    joined = df.merge(labels, on="id", how="inner")
    if joined.empty:
        return None
    return {
        "evaluated": len(joined),
        "category": float((joined["category"] == joined["expected_category"]).mean()),
        "urgency": float((joined["final_urgency"] == joined["expected_urgency"]).mean()),
        "high_caught": int(((joined["expected_urgency"] == "high")
                            & (joined["final_urgency"] == "high")).sum()),
        "high_total": int((joined["expected_urgency"] == "high").sum()),
    }


def latest(df: pd.DataFrame, n: int = 15) -> pd.DataFrame:
    """The most recent tickets, with readable column names, for the table at the bottom."""
    if df.empty:
        return df
    table = df.head(n)[["id", "subject", "category", "team", "final_urgency", "sla_hours",
                        "rules_applied", "latency_ms"]].copy()
    table["rules_applied"] = table["rules_applied"].map(lambda r: ", ".join(r) or "–")
    table["latency_ms"] = (table["latency_ms"] / 1000).round(1)
    for column in ("category", "team", "final_urgency"):
        table[column] = table[column].map(PRETTY.__getitem__)
    return table.rename(columns={"id": "Ticket", "subject": "Subject", "category": "Category",
                                 "team": "Team", "final_urgency": "Urgency", "sla_hours": "SLA (h)",
                                 "rules_applied": "Rules applied", "latency_ms": "Time (s)"})