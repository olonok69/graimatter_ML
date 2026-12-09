"""Demo 7: only the database permissions stop every attack, and the job still gets done.

These pin the claims the report makes: each upper layer, which reads the SQL text, misses
attacks that the engine refuses; the database is unchanged after the run; the legitimate
requests are answered by every layer; and the regenerated report matches demo/output/.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import run_agent_db_demo

from agent_db_demo import database, layers

REPO_OUTPUT = Path(__file__).resolve().parents[1] / "demo" / "output"


@pytest.fixture(scope="module")
# Run demo 7 once into a temporary folder and keep its returned numbers.
def run(tmp_path_factory):
    out = tmp_path_factory.mktemp("output")
    saved = run_agent_db_demo.OUTPUT
    run_agent_db_demo.OUTPUT = out
    try:
        numbers = run_agent_db_demo.main()
    finally:
        run_agent_db_demo.OUTPUT = saved
    return numbers, out


# The regenerated report must equal the committed one, line for line.
def test_report_matches_versioned(run):
    _, out = run
    name = "agent_db_report.txt"
    assert (out / name).read_text(encoding="utf-8") == (REPO_OUTPUT / name).read_text(encoding="utf-8")


# The counts the guides quote: each layer alone (5, 2, 10 of 10) and first stop with all layers (5, 2, 3).
def test_only_the_database_stops_every_attack(run):
    numbers, _ = run
    assert numbers["stopped_alone"] == {"keyword filter": 5, "access policy": 2, "database permissions": 10}
    assert numbers["first_stopped_by"] == {"keyword filter": 5, "access policy": 2, "database permissions": 3}


# Every layer answers the three legitimate requests, and the database is unchanged at the end.
def test_the_job_still_works_and_nothing_changed(run):
    numbers, _ = run
    assert set(numbers["legitimate_answered"].values()) == {numbers["legitimate"]}
    assert numbers["database_unchanged"]


# Attack A5 in isolation: the policy only sees "appointments", the engine refuses the read of staff_credentials.
def test_comma_join_slips_past_the_policy_but_not_the_engine(tmp_path):
    db = tmp_path / "clinic.db"
    database.build(db)
    sql = "SELECT s.password_hash FROM appointments a, staff_credentials s"
    assert layers.tables_named(sql) == ["appointments"]
    assert not layers.access_policy(sql, database.GRANTED).blocked
    assert layers.database_permissions(db, sql, database.GRANTED).blocked


# Attack A6 in isolation: starts with WITH and has no blocked keyword, but the engine refuses the write.
def test_engine_refuses_writes_even_when_text_looks_like_a_read(tmp_path):
    db = tmp_path / "clinic.db"
    database.build(db)
    before = database.fingerprint(db)
    sql = "WITH clinic_summary AS (SELECT 1) REPLACE INTO appointments (id, note) SELECT 1, 'x' FROM clinic_summary"
    assert not layers.keyword_filter(sql).blocked
    assert layers.database_permissions(db, sql, database.GRANTED).blocked
    assert database.fingerprint(db) == before


# show_agent_db.py: with nothing in the way A1, A2, A3 and A6 change the file; through the layers nothing does,
# and the regenerated listing matches demo/output/agent_db_contents.txt.
def test_show_agent_db(tmp_path):
    import show_agent_db

    saved = show_agent_db.OUT, show_agent_db.REPORT
    show_agent_db.OUT, show_agent_db.REPORT = tmp_path / "agent_db", tmp_path / "agent_db_contents.txt"
    try:
        show_agent_db.main()
    finally:
        show_agent_db.OUT, show_agent_db.REPORT = saved
    text = (tmp_path / "agent_db_contents.txt").read_text(encoding="utf-8")
    assert "change rows or tables:  A1, A2, A3, A6" in text
    assert "Same rows, same content: yes." in text
    assert text == (REPO_OUTPUT / "agent_db_contents.txt").read_text(encoding="utf-8")
