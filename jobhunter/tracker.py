"""Planilha de acompanhamento (data/tracker.csv) — abre no Excel/Google Sheets."""
from __future__ import annotations

import csv
from datetime import date, datetime
from pathlib import Path

FIELDS = ["job_id", "company", "title", "location", "score", "url",
          "filled_at", "status", "submitted_at", "missing_fields"]
# status: preenchida -> enviada | pulada


class Tracker:
    def __init__(self, path: Path):
        self.path = path
        self.rows: dict[str, dict] = {}
        if path.exists():
            with path.open(newline="", encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    self.rows[r["job_id"]] = r

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            w.writerows(self.rows.values())

    def handled_ids(self) -> set[str]:
        """Vagas que não devem voltar para a fila (enviadas ou puladas de propósito)."""
        return {k for k, r in self.rows.items() if r["status"] in ("enviada", "enviada?", "pulada")}

    def filled_today(self) -> int:
        today = date.today().isoformat()
        return sum(1 for r in self.rows.values() if r["filled_at"].startswith(today))

    def mark_filled(self, job: dict, missing: list[str]):
        self.rows[job["id"]] = {
            "job_id": job["id"], "company": job["company"], "title": job["title"],
            "location": job.get("location", ""), "score": job.get("score", ""),
            "url": job["apply_url"], "filled_at": datetime.now().isoformat(timespec="seconds"),
            "status": "preenchida", "submitted_at": "", "missing_fields": " | ".join(missing),
        }

    def set_status(self, job_id: str, status: str):
        r = self.rows[job_id]
        r["status"] = status
        if status == "enviada":
            r["submitted_at"] = datetime.now().isoformat(timespec="seconds")
