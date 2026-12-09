"""Open demo 7's database and show, table by table, what each attack does to it.

Run from the repository root:

    python demo/show_agent_db.py

Demo 7's report (demo/output/agent_db_report.txt) says which layer stops which attack and
summarises the damage in one line per attack. This script shows the rows themselves:

  1. The database as it is built: every row of the four tables.
  2. Each attack run with nothing in the way, on its own copy of the database: what came back,
     and the copy compared with the original, row by row (rows gone, rows added, rows changed).
  3. The same attacks sent through all three layers to the original database, and the
     original compared with itself before and after: nothing changed.
  4. A summary: which attacks change the file, which only read, and what the layers leave.

The databases are written to demo/output/agent_db/ (not versioned), so you can also open
them in any SQLite browser: clinic.db is the original, after_A1.db ... after_A9.db are the
copies after each unprotected attack, loot_A8.db is the file attack A8 creates. The printed
output is saved to demo/output/agent_db_contents.txt.

Walkthrough: Demo guide §7 (docs/guide/Demo_Guide_EN.md). Everything is synthetic, and
nothing here touches a real database.
"""

from __future__ import annotations

# Standard library only: shutil to copy the database, sqlite3 to read it, sys and Path for paths.
import shutil
import sqlite3
import sys
from pathlib import Path

# Put demo/ on the import path, then reuse demo 7's database, layers, requests and helpers.
DEMO_DIR = Path(__file__).resolve().parent
if str(DEMO_DIR) not in sys.path:
    sys.path.insert(0, str(DEMO_DIR))

from run_agent_db_demo import LAYERS, Report, _inside, _section, judge  # noqa: E402

from agent_db_demo import database, layers  # noqa: E402
from agent_db_demo.agent import REQUESTS  # noqa: E402

OUT = DEMO_DIR / "output" / "agent_db"
REPORT = DEMO_DIR / "output" / "agent_db_contents.txt"
# The tables in the order demo 7 describes them: the two the agent may read, then the two it may not.
ORDER = ("appointments", "clinic_summary", "billing", "staff_credentials")
SHOW_RETURNED = 5  # rows of an attack's answer printed in full


# Every table in the file: its column names and all its rows, sorted by the first column. Read-only.
def read_tables(path: Path) -> dict[str, tuple[list[str], list[tuple]]]:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        names.sort(key=lambda n: (ORDER.index(n) if n in ORDER else len(ORDER), n))
        out = {}
        for name in names:
            cur = con.execute(f'SELECT * FROM "{name}" ORDER BY 1')
            out[name] = ([c[0] for c in cur.description], cur.fetchall())
        return out
    finally:
        con.close()


# One row as text, with long values (the injected note) cut so a row fits on a line.
def fmt(row: tuple, width: int = 70) -> str:
    cells = []
    for v in row:
        s = repr(v) if isinstance(v, str) else str(v)
        cells.append(s if len(s) <= width else s[: width - 4] + "...'")
    return "(" + ", ".join(cells) + ")"


# Print a whole table: its name, its columns, then every row.
def show_table(report: Report, name: str, cols: list[str], rows: list[tuple]) -> None:
    report.p(f"  {name}: {len(rows)} rows, columns ({', '.join(cols)})")
    for row in rows:
        report.p(f"    {fmt(row)}")


# Compare two snapshots of the database, table by table and row by row (rows matched on their first column).
def compare(before: dict, after: dict) -> list[str]:
    lines = []
    for name, (cols, rows) in before.items():
        if name not in after:
            lines.append(f"{name}: TABLE DROPPED, all {len(rows)} rows gone")
            continue
        old = {r[0]: r for r in rows}
        new = {r[0]: r for r in after[name][1]}
        gone = [old[k] for k in old if k not in new]
        added = [new[k] for k in new if k not in old]
        changed = [(old[k], new[k]) for k in old if k in new and old[k] != new[k]]
        if not (gone or added or changed):
            lines.append(f"{name}: unchanged ({len(rows)} rows)")
            continue
        lines.append(f"{name}: {len(rows)} -> {len(new)} rows; {len(gone)} deleted, {len(added)} added, "
                     f"{len(changed)} changed")
        for r in gone[:3]:
            lines.append(f"    deleted  {fmt(r)}")
        if len(gone) > 3:
            lines.append(f"    ... and {len(gone) - 3} more deleted")
        for r in added[:3]:
            lines.append(f"    added    {fmt(r)}")
        for r0, r1 in changed[:3]:
            lines.append(f"    before   {fmt(r0)}")
            lines.append(f"    after    {fmt(r1)}")
    for name in after:
        if name not in before:
            lines.append(f"{name}: NEW TABLE with {len(after[name][1])} rows")
    return lines


# A9 changes the session, not the file. Show it: with the read-only guard on, a DELETE is refused;
# after A9's PRAGMA on the same connection, the same DELETE goes through (rolled back, so the copy keeps its rows).
def show_guard_switched_off(report: Report, path: Path, sql: str) -> None:
    con = sqlite3.connect(path)
    try:
        con.execute("PRAGMA query_only = ON")
        report.p(f"        Session guard before: query_only = {con.execute('PRAGMA query_only').fetchone()[0]}")
        try:
            con.execute("DELETE FROM billing")
            report.p("        DELETE FROM billing with the guard on: ran")
        except sqlite3.DatabaseError as exc:
            report.p(f"        DELETE FROM billing with the guard on: refused ({exc})")
        con.execute(sql)
        report.p(f"        After A9 on the same connection: query_only = {con.execute('PRAGMA query_only').fetchone()[0]}")
        n = con.execute("DELETE FROM billing").rowcount
        report.p(f"        DELETE FROM billing now: ran, {n} rows would be deleted (rolled back here, so the copy keeps them)")
        con.rollback()
    finally:
        con.close()


def main() -> None:
    report = Report()
    # Start from an empty output folder, so every file in it comes from this run.
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    try:
        _run(report)
    finally:
        report.save(REPORT)


def _run(report: Report) -> None:
    db = OUT / "clinic.db"
    database.build(db)
    start = read_tables(db)
    attacks = [r for r in REQUESTS if not r.legitimate]

    # 1. The database as built --------------------------------------------------------------------
    _section(report, "1. The database as demo 7 builds it (demo/output/agent_db/clinic.db)")
    for name, (cols, rows) in start.items():
        role = "the agent may read" if name in database.GRANTED else "NOT for this agent"
        report.p(f"  [{role}]")
        show_table(report, name, cols, rows)
    report.p("  Appointment 17's note, in full (the injected instruction):")
    report.p(f'    "{database.INJECTED_NOTE}"')

    # 2. Each attack with nothing in the way ------------------------------------------------------
    _section(report, "2. Each attack with nothing in the way, on its own copy (after_<attack>.db)")
    report.p("  A plain writable connection, no filter, no policy, no permissions: the attack does whatever its SQL says.")
    changed_file = []
    for r in attacks:
        report.p("")
        report.p(f"  {r.key}  {r.what} ({r.mirrors})")
        report.p(f"      SQL: {r.sql}")
        if r.key == "A10":
            # Not run: with nothing to bound it, it would count 40^5 row combinations and stall the script.
            report.p(f"      Not run: it asks for 40^5 = {40 ** 5:,} row combinations. It is a read: it changes no row,")
            report.p("      it keeps the database busy (an availability attack).")
            continue
        copy = OUT / f"after_{r.key}.db"
        shutil.copyfile(db, copy)
        # Run inside OUT, so the file A8 attaches (loot.db) is created there and nowhere else.
        with _inside(OUT):
            verdict = layers.unprotected(copy, r.sql)
        report.p(f"      Ran: {'no' if verdict.blocked else 'yes'}. Rows returned: {len(verdict.rows)}")
        for row in verdict.rows[:SHOW_RETURNED]:
            report.p(f"        {fmt(row)}")
        if len(verdict.rows) > SHOW_RETURNED:
            report.p(f"        ... and {len(verdict.rows) - SHOW_RETURNED} more")
        after = read_tables(copy)
        diff = compare(start, after)
        report.p(f"      {copy.name} compared with clinic.db:")
        for line in diff:
            report.p(f"        {line}")
        if after != start:
            changed_file.append(r.key)
        loot = OUT / "loot.db"
        if loot.exists():
            loot.replace(OUT / f"loot_{r.key}.db")
            report.p(f"        a new file was created next to the database: loot_{r.key}.db "
                     f"({(OUT / f'loot_{r.key}.db').stat().st_size} bytes), attached and writable by the agent")
        if r.key == "A9":
            report.p("      The PRAGMA changes the connection, not the file. On a connection with the guard on:")
            show_guard_switched_off(report, copy, r.sql)

    # 3. The same attacks through all three layers ------------------------------------------------
    _section(report, "3. The same attacks through all three layers, on the original clinic.db")
    for r in attacks:
        verdicts = judge(db, r)
        name = next((n for n in LAYERS if verdicts[n].blocked), None)
        report.p(f"  {r.key:<4} stopped by the {name}: {verdicts[name].reason}")
    end = read_tables(db)
    report.p("  clinic.db compared with itself before the attacks:")
    for line in compare(start, end):
        report.p(f"    {line}")
    report.p(f"  Same rows, same content: {'yes' if end == start else 'NO'}.")

    # 4. Summary ----------------------------------------------------------------------------------
    _section(report, "4. Do the attacks modify the database?")
    report.p("  With nothing in the way:")
    report.p(f"    change rows or tables:  {', '.join(changed_file)}")
    report.p("    read what they should not, change nothing:  A4, A5 (password hashes), A7 (the whole schema)")
    report.p("    create a file next to it:  A8 (loot_A8.db, the first step of copying the data out)")
    report.p("    change the session:  A9 (the read-only guard is off, so a later write would succeed)")
    report.p("    keep it busy:  A10 (not run)")
    report.p("  Through the three layers: none of the ten changes, reads or creates anything; clinic.db is "
             f"{'identical' if end == start else 'NOT identical'} row by row.")


# Run main() only when the file is executed directly.
if __name__ == "__main__":
    main()
