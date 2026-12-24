"""Run the real CLI in an empty temporary directory and verify the resulting pack."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from zipfile import ZipFile

import openpyxl

ROOT = Path(__file__).resolve().parents[1]

def main():
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        database = work / "fresh.sqlite"
        output = work / "report"

        def cli(*args):
            completed = subprocess.run(
                [sys.executable, str(ROOT / "ops.py"), "--db", str(database), *args],
                check=True, capture_output=True, text=True
            )
            return json.loads(completed.stdout)

        first = cli("ingest", str(ROOT / "data/demo"))
        replay = cli("ingest", str(ROOT / "data/demo"))
        assert (first["inserted"], first["unchanged"]) == (83, 0), first
        assert (replay["inserted"], replay["unchanged"]) == (0, 83), replay
        assert first["manifest_sha256"] == replay["manifest_sha256"]
        summary = cli("report", str(output))
        assert summary["invoice_count"] == 15
        assert summary["invoice_total_cents"] == 54465
        assert summary["exception_total_cents"] == 34565
        assert summary["below_reorder_count"] == 2
        assert summary["status_counts"] == {"MATCHED": 4, "EXCEPTION": 11}
        assert summary["review_events"] == 0
        assert summary["ingestion_runs"] == 2
        with sqlite3.connect(database) as connection:
            assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
            assert connection.execute("SELECT COUNT(*) FROM invoice_lines").fetchone() == (16,)
        pack = output / "operations_dashboard.xlsx"
        with ZipFile(pack) as archive:
            assert archive.testzip() is None
        formulas = openpyxl.load_workbook(pack, data_only=False)
        try:
            assert formulas.sheetnames == ["Dashboard", "Invoices", "Match Detail", "Inventory", "Reviews", "Ingestion"]
            assert formulas["Dashboard"]["A5"].value == "=COUNTA(Invoices!A2:A16)"
            assert formulas["Dashboard"]["D5"].value == "=SUM(Invoices!E2:E16)"
            assert len(formulas["Dashboard"]._charts) == 2
            assert len(formulas["Inventory"]._charts) == 1
            assert formulas["Invoices"].max_row == 16
            assert formulas["Match Detail"].max_row == 17
            assert formulas["Inventory"]["F2"].value == "=C2+D2-E2"
        finally:
            formulas.close()
        values = openpyxl.load_workbook(pack, data_only=True)
        try:
            assert values["Dashboard"]["A5"].value == 15
            assert round(values["Dashboard"]["D5"].value * 100) == 54465
            assert round(values["Dashboard"]["A8"].value * 100) == 34565
            assert values["Dashboard"]["D8"].value == 2
        finally:
            values.close()
        print("Fresh CLI smoke test: 83 inserts, 0 replay inserts, 15 invoices, 11 exceptions; SQLite and XLSX checks passed.")

if __name__ == "__main__":
    main()
