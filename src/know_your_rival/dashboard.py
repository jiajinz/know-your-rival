"""Read-only local dashboard: a static HTML page summarising the local store.

The page reads the evidence and findings database, the rights records, and the collection ledger.
It opens the database in read-only mode, never creates files, and writes only the HTML file the user
asks for. The page contains no scripts and no external links.
"""

from __future__ import annotations

import html
import json
import sqlite3
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _rows(db: Path, sql: str) -> list[tuple[Any, ...]]:
    if not db.exists():
        return []
    connection = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return list(connection.execute(sql).fetchall())
    finally:
        connection.close()


def _table(headers: list[str], rows: list[list[object]]) -> str:
    head = "".join(f"<th>{html.escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{html.escape(str(cell))}</td>" for cell in row) + "</tr>" for row in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body or '<tr><td colspan=99>none</td></tr>'}</tbody></table>"


def render_dashboard(home: str | Path) -> str:
    home = Path(home)
    db = home / "kyr.sqlite"
    evidence_rows = _rows(db, "SELECT kind, confidence, rights_status, pii_flag FROM evidence")
    findings_rows = _rows(db, "SELECT dimension, type, reviewed_by_user FROM findings")

    by_kind = Counter(row[0] for row in evidence_rows)
    by_confidence = Counter(row[1] for row in evidence_rows)
    personal = sum(1 for row in evidence_rows if row[3])
    reviewed = sum(1 for row in findings_rows if row[2])
    by_dimension = Counter(row[0] for row in findings_rows)

    rights_dir = home / "rights"
    rights = []
    if rights_dir.exists():
        for file in sorted(rights_dir.glob("*.json")):
            record = json.loads(file.read_text(encoding="utf-8"))
            rights.append([record.get("domain", file.stem), record.get("overall", ""), record.get("reviewed_at", "")])

    ledger_path = home / "collection_ledger.jsonl"
    events = []
    if ledger_path.exists():
        events = [json.loads(line) for line in ledger_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    runs = sum(1 for e in events if e.get("kind") == "run_started")
    captured = sum(1 for e in events if e.get("kind") == "capture" and e.get("status") == "captured")
    blocked = sum(1 for e in events if e.get("kind") == "capture" and e.get("status") == "blocked")
    refused = sum(1 for e in events if e.get("kind") == "refused")

    generated = datetime.now(tz=timezone.utc).isoformat(timespec="seconds")
    store_note = "no store found at this location" if not db.exists() and not rights and not events else "found"
    sections = [
        "<h1>Know Your Rival: local store</h1>",
        f"<p class='meta'>Read-only view. Generated {html.escape(generated)}. Store: {html.escape(store_note)}.</p>",
        "<h2>Evidence</h2>",
        f"<p>{len(evidence_rows)} item(s); {personal} flagged for personal data.</p>",
        _table(["Kind", "Items"], [[k, v] for k, v in sorted(by_kind.items())]),
        _table(["Confidence", "Items"], [[k, v] for k, v in sorted(by_confidence.items())]),
        "<h2>Findings</h2>",
        f"<p>{len(findings_rows)} finding(s); {reviewed} accepted by the user, "
        f"{len(findings_rows) - reviewed} not yet reviewed.</p>",
        _table(["Dimension", "Findings"], [[k, v] for k, v in sorted(by_dimension.items())]),
        "<h2>Rights reviews</h2>",
        _table(["Domain", "Overall", "Reviewed at"], rights),
        "<h2>Collection</h2>",
        _table(
            ["Runs", "Captured pages", "Blocked pages", "Refused checks"],
            [[str(runs), str(captured), str(blocked), str(refused)]],
        ),
    ]
    body = "\n".join(sections)
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<title>Know Your Rival: local store</title>"
        "<style>body{font-family:system-ui,sans-serif;margin:16px;color:#1d2b3a;background:#fff}"
        "table{border-collapse:collapse;margin:8px 0}th,td{border:1px solid #c9d3de;padding:4px 8px;text-align:left}"
        "th{background:#eef3f8}.meta{color:#5a6b7d}</style></head><body>"
        f"{body}</body></html>\n"
    )
