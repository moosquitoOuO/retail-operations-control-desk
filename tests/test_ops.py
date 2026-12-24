import csv
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
import openpyxl

ROOT=Path(__file__).resolve().parents[1]

class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name); self.input=self.base/"input"; shutil.copytree(ROOT/"data/demo",self.input)
        self.db=self.base/"test.sqlite"; self.out=self.base/"report"
        self.cli("ingest",str(self.input))
    def cli(self,*args,ok=True):
        p=subprocess.run([sys.executable,str(ROOT/"ops.py"),"--db",str(self.db),*args],capture_output=True,text=True)
        self.assertEqual(p.returncode,0 if ok else 1,p.stdout+p.stderr)
        return json.loads(p.stdout) if ok else p.stderr
    def change(self,file,fn):
        path=self.input/file
        with path.open(newline="") as f:
            r=csv.reader(f); rows=list(r)
        with path.open("w",newline="") as f: csv.writer(f).writerows(fn(rows))
    def report(self):
        self.cli("report",str(self.out))
        return json.loads((self.out/"report.json").read_text())
    def lookup(self,payload,iid): return next(x for x in payload["invoices"] if x["invoice_id"]==iid)
    def counts(self):
        with sqlite3.connect(self.db) as d:
            return tuple(d.execute(f"select count(*) from {t}").fetchone()[0] for t in ["suppliers","products","purchase_orders","po_lines","receipts","invoices","invoice_lines","sales","ingestion_runs"])
    def test_exact_replay(self):
        before=self.counts(); res=self.cli("ingest",str(self.input))
        self.assertEqual((res["inserted"],res["unchanged"]),(0,83)); self.assertEqual(self.counts()[:-1],before[:-1])
    def test_positive_split_receipt_and_invoice(self):
        p=self.report()
        self.assertEqual({i["invoice_id"] for i in p["invoices"] if i["status"]=="MATCHED"},{"I01","I02","I09","I15"})
        self.assertEqual(self.lookup(p,"I01")["lines"][0]["received"],50)
        self.assertEqual(self.lookup(p,"I09")["lines"][0]["billed"],50)
        self.assertEqual(p["summary"]["invoice_total_cents"],54465)
    def test_exception_matrix(self):
        p=self.report()
        expected={"I03":"BILLED_EXCEEDS_RECEIVED","I04":"UNIT_PRICE_MISMATCH","I05":"SUPPLIER_MISMATCH","I06":"NO_RECEIPT","I07":"BILLED_EXCEEDS_ORDERED","I08":"SKU_MISMATCH","I10":"DUPLICATE_SUPPLIER_REFERENCE","I11":"DUPLICATE_SUPPLIER_REFERENCE","I12":"BILLED_EXCEEDS_ORDERED","I13":"BILLED_EXCEEDS_ORDERED","I14":"UNIT_PRICE_MISMATCH"}
        for iid,flag in expected.items():
            self.assertIn(flag,self.lookup(p,iid)["flags"]); self.assertEqual(self.lookup(p,iid)["status"],"EXCEPTION")
        self.assertEqual(len(self.lookup(p,"I14")["lines"]),2)
        self.assertEqual(p["summary"]["exception_total_cents"],34565)
    def test_conflict_rolls_back_preceding_insert(self):
        before=self.counts()
        self.change("suppliers.csv",lambda r:r+[["S99","Fictional"]])
        self.change("products.csv",lambda r:[r[0],["A","changed","30","15"]]+r[2:])
        self.assertIn("conflicting key",self.cli("ingest",str(self.input),ok=False)); self.assertEqual(before,self.counts())
    def test_reject_fractional_cent(self):
        before=self.counts()
        self.change("po_lines.csv",lambda r:r+[["P01","2","A","1","2.001"]])
        self.assertIn("2 decimals",self.cli("ingest",str(self.input),ok=False)); self.assertEqual(before,self.counts())
    def test_reject_orphan(self):
        before=self.counts()
        self.change("receipts.csv",lambda r:r+[["X01","P999","1","2026-11-01","4"]])
        self.assertIn("FOREIGN KEY",self.cli("ingest",str(self.input),ok=False)); self.assertEqual(before,self.counts())
    def test_reject_invalid_date_quantity_and_header(self):
        before=self.counts()
        for field,bad in [(2,"2026-02-30"),(3,"-1"),(3,"1.1")]:
            file="sales.csv"
            shutil.copy(ROOT/"data/demo"/file,self.input/file)
            def corrupt(r):
                r[-1][1 if field==2 else field]=bad
                return r
            self.change(file,corrupt)
            self.cli("ingest",str(self.input),ok=False); self.assertEqual(before,self.counts())
        self.change("sales.csv",lambda r:[["broken"]]+r[1:]); self.assertIn("unexpected columns",self.cli("ingest",str(self.input),ok=False))
    def test_review_history_and_snapshot_stale(self):
        self.cli("review","I03","hold","--reviewer","tester","--note","Missing receipt")
        self.cli("review","I03","release","--reviewer","tester","--note","Fictional override")
        p=self.report(); self.assertEqual(self.lookup(p,"I03")["status"],"REVIEW_RELEASED"); self.assertEqual(len(p["review_events"]),2)
        self.change("receipts.csv",lambda r:r+[["RX03","P03","1","2026-10-10","25"]])
        self.cli("ingest",str(self.input)); p=self.report()
        self.assertEqual(self.lookup(p,"I03")["status"],"REVIEW_STALE"); self.assertEqual(self.lookup(p,"I03")["flags"],[])
        self.cli("review","I03","release","--reviewer","tester","--note","New receipt reconciled against quantity")
        self.assertEqual(self.lookup(self.report(),"I03")["status"],"REVIEW_RELEASED")
    def test_workbook_formula_and_cached_results(self):
        self.report(); path=self.out/"operations_dashboard.xlsx"
        with path.open("rb") as file:
            f=openpyxl.load_workbook(file,data_only=False)
            self.assertEqual(f["Dashboard"]["A5"].value,"=COUNTA(Invoices!A2:A16)")
            self.assertEqual(f["Dashboard"]["D5"].value,"=SUM(Invoices!E2:E16)")
            self.assertTrue(f["Dashboard"]["A8"].value.startswith("=SUMIF"))
            self.assertEqual(len(f["Dashboard"]._charts),2)
            self.assertEqual(len(f["Inventory"]._charts),1)
            self.assertEqual(f["Inventory"]["F2"].value,"=C2+D2-E2")
        with path.open("rb") as file:
            v=openpyxl.load_workbook(file,data_only=True)
            self.assertEqual(v["Dashboard"]["A5"].value,15)
            self.assertAlmostEqual(v["Dashboard"]["D5"].value,544.65)
            self.assertAlmostEqual(v["Dashboard"]["A8"].value,345.65)
            self.assertEqual(v["Dashboard"]["D8"].value,2)
            self.assertEqual(v["Invoices"].max_row,16)
            self.assertEqual(v["Match Detail"].max_row,17)
            for i in range(2,6):
                sh=v["Inventory"]
                self.assertEqual(sh.cell(i,6).value,sh.cell(i,3).value+sh.cell(i,4).value-sh.cell(i,5).value)
    def test_formula_injection_guard(self):
        self.change("suppliers.csv",lambda r:r+[["S99","=1+1"]])
        self.change("purchase_orders.csv",lambda r:r+[["P99","S99","2026-11-01"]])
        self.change("po_lines.csv",lambda r:r+[["P99","1","A","1","1.00"]])
        self.change("invoices.csv",lambda r:r+[["I99","S99","=1+1","2026-11-02"]])
        self.change("invoice_lines.csv",lambda r:r+[["I99","1","P99","1","A","1","1.00"]])
        self.cli("ingest",str(self.input)); self.report()
        with (self.out/"operations_dashboard.xlsx").open("rb") as file:
            book=openpyxl.load_workbook(file)
            self.assertEqual(book["Invoices"]["C17"].data_type,"s")
        with (self.out/"invoices.csv").open(encoding="utf-8-sig") as f:
            rows=list(csv.reader(f))
        self.assertEqual(rows[-1][2],"'=1+1")
if __name__=="__main__": unittest.main()
