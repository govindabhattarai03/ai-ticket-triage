from pathlib import Path

from streamlit.testing.v1 import AppTest

from app import config
from app.batch import load_tickets as load_ticket_file
from app.batch import run_batch
from app.dashboard_data import (PRETTY, accuracy, kpis, latest, load_tickets, team_counts,
                                urgency_counts)
from app.llm.fake import FakeLLM
from app.store import SQLiteTicketStore

DATASET = Path(__file__).parent.parent / "data" / "sample_tickets.jsonl"


def filled_db(tmp_path, n=50, model="fake") -> str:
    db = str(tmp_path / "tickets.db")
    llm = FakeLLM()
    llm.name = model
    run_batch(load_ticket_file(DATASET)[:n], SQLiteTicketStore(db), llm, log=lambda *a: None)
    return db


def test_missing_database_gives_an_empty_table(tmp_path):
    assert load_tickets(str(tmp_path / "nope.db")).empty
    assert load_tickets(":memory:").empty


def test_kpis_and_counts(tmp_path):
    df = load_tickets(filled_db(tmp_path))
    k = kpis(df)
    assert k["tickets"] == 50
    assert k["high"] == (df["final_urgency"] == "high").sum()

    teams = team_counts(df)
    assert teams["tickets"].sum() == 50
    assert list(teams["tickets"]) == sorted(teams["tickets"], reverse=True)   # largest first

    urgency = urgency_counts(df)
    assert list(urgency["urgency"]) == ["high", "medium", "low"]               # natural order
    assert urgency["tickets"].sum() == 50


def test_cost_is_estimated_for_a_known_model(tmp_path):
    k = kpis(load_tickets(filled_db(tmp_path, n=5, model="gemini-3.5-flash-lite")))
    assert k["cost_per_1000"] is not None and k["cost_per_1000"] > 0


def test_accuracy_joins_results_with_the_labels(tmp_path):
    acc = accuracy(load_tickets(filled_db(tmp_path, n=20)), DATASET)
    assert acc["evaluated"] == 20
    assert 0 <= acc["category"] <= 1 and 0 <= acc["urgency"] <= 1


def test_latest_table_has_readable_values(tmp_path):
    table = latest(load_tickets(filled_db(tmp_path)), n=5)
    assert len(table) == 5
    assert "Team" in table.columns and "_" not in "".join(table["Team"])
    assert PRETTY["account_support"] == "Account support"


def test_dashboard_page_renders(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_PATH", filled_db(tmp_path))
    at = AppTest.from_file(str(Path(__file__).parent.parent / "app" / "dashboard.py"),
                           default_timeout=60).run()
    assert not at.exception
    labels = [m.label for m in at.metric]
    assert "Tickets routed" in labels and "Category accuracy" in labels
    assert at.metric[0].value == "50"


def test_dashboard_page_without_data_shows_a_hint(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_PATH", str(tmp_path / "empty.db"))
    at = AppTest.from_file(str(Path(__file__).parent.parent / "app" / "dashboard.py"),
                           default_timeout=60).run()
    assert not at.exception
    assert "No triaged tickets yet" in at.info[0].value


def test_dashboard_reads_a_database_created_before_stage_5(tmp_path, monkeypatch):
    """Old databases have no metric columns: the dashboard must still work (it only reads)."""
    import sqlite3
    db = str(tmp_path / "old.db")
    conn = sqlite3.connect(db)
    conn.execute("""CREATE TABLE tickets (id TEXT PRIMARY KEY, customer_email TEXT NOT NULL,
        subject TEXT NOT NULL, body TEXT NOT NULL, received_at TEXT NOT NULL, status TEXT NOT NULL,
        category TEXT, llm_urgency TEXT, summary TEXT, confidence REAL, reason TEXT, model TEXT,
        attempts INTEGER, llm_needs_review INTEGER, team TEXT, final_urgency TEXT, sla_hours INTEGER,
        rules_applied TEXT, needs_human_review INTEGER, updated_at TEXT NOT NULL)""")
    conn.execute("""INSERT INTO tickets VALUES ('T001', 'a@b.fr', 'App crashes', 'It crashes on export',
        '2026-10-28T10:00:00+00:00', 'routed', 'bug', 'medium', 'Crash on export', 0.9, 'Crash',
        'gemini-3.5-flash-lite', 1, 0, 'engineering', 'medium', 24, '[]', 0, '2026-10-28T10:00:00+00:00')""")
    conn.commit()
    conn.close()

    df = load_tickets(db)
    assert kpis(df)["median_seconds"] is None          # no timing measured yet: shown as "–"
    assert len(latest(df)) == 1                         # the table still renders

    monkeypatch.setattr(config, "DATABASE_PATH", db)
    at = AppTest.from_file(str(Path(__file__).parent.parent / "app" / "dashboard.py"),
                           default_timeout=60).run()
    assert not at.exception