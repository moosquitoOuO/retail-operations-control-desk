"""Local retail operations demo: validate, ingest, match, review and export."""
import argparse
import csv
import hashlib
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from decimal import Decimal

ROOT = Path(__file__).resolve().parent
SCHEMA = ROOT / "schema.sql"
SPECS = {
    "suppliers": ("supplier_id name", 1),
    "products": ("sku name opening_qty reorder_point", 1),
    "purchase_orders": ("po_id supplier_id order_date", 1),
    "po_lines": ("po_id line_no sku qty unit_price", 2),
    "receipts": ("receipt_id po_id line_no receipt_date qty", 1),
    "invoices": ("invoice_id supplier_id supplier_ref invoice_date", 1),
    "invoice_lines": ("invoice_id line_no po_id po_line sku qty unit_price", 2),
    "sales": ("sale_id sale_date sku qty", 1),
}
IDS = {"supplier_id","sku","po_id","receipt_id","invoice_id","sale_id"}
INTEGER = {"line_no","po_line","qty","opening_qty","reorder_point"}
MONEY = re.compile(r"^[0-9]{1,7}(?:\.[0-9]{1,2})?$")
# Constrain identifiers, allow plain names/ref text (exports protect against formula injection).
ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
def normalized(field,value):
    if not isinstance(value,str) or not value.strip() or value != value.strip() or len(value)>200 or any(ord(c)<32 for c in value):
        raise ValueError(f"invalid {field}")
    if field in IDS:
        if not ID.fullmatch(value): raise ValueError(f"invalid ID {field}")
    elif field in INTEGER:
        if not value.isascii() or not value.isdecimal() or len(value)>7: raise ValueError(f"invalid integer {field}")
        n=int(value)
        if n< (0 if field in ("opening_qty","reorder_point") else 1): raise ValueError(f"invalid range {field}")
        return n
    elif field=="unit_price":
        if not MONEY.fullmatch(value): raise ValueError("unit_price requires nonnegative CAD with at most 2 decimals")
        return int(Decimal(value)*100)
    elif field.endswith("_date"):
        if date.fromisoformat(value).isoformat()!=value: raise ValueError(f"invalid ISO date {field}")
    return value

def connect(path):
    db=sqlite3.connect(path)
    db.row_factory=sqlite3.Row
    db.executescript(SCHEMA.read_text())
    return db

def ingest(db,folder):
    staged=[]; manifest={}
    for table,(colstr,keylen) in SPECS.items():
        cols=colstr.split(); path=Path(folder)/f"{table}.csv"
        manifest[path.name]=hashlib.sha256(path.read_bytes()).hexdigest()
        with path.open(encoding="utf-8-sig",newline="") as f:
            r=csv.DictReader(f)
            if r.fieldnames != cols: raise ValueError(f"{path.name}: unexpected columns; expected {cols}")
            for row in r:
                try:
                    if None in row: raise ValueError("extra CSV fields")
                    values=tuple(normalized(c,row[c]) for c in cols)
                except ValueError as e: raise ValueError(f"{path.name}:{r.line_num}: {e}") from e
                staged.append((table,["unit_cents" if c=="unit_price" else c for c in cols],keylen,values))
    digest=hashlib.sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest()
    inserted=unchanged=0
    # Atomic append-only batch. An existing primary key with different content is not silently overwritten.
    with db:
        db.execute("BEGIN IMMEDIATE")
        for table,cols,keylen,values in staged:
            criteria=" AND ".join(f"{c}=?" for c in cols[:keylen])
            previous=db.execute(f"SELECT {','.join(cols)} FROM {table} WHERE {criteria}",values[:keylen]).fetchone()
            if previous is not None:
                if tuple(previous)!=values: raise ValueError(f"{table}: conflicting key {values[:keylen]}")
                unchanged+=1
            else:
                db.execute(f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",values)
                inserted+=1
        if db.execute("SELECT 1 FROM invoices i LEFT JOIN invoice_lines l USING(invoice_id) WHERE l.invoice_id IS NULL").fetchone():
            raise ValueError("invoice without lines")
        if db.execute("SELECT 1 FROM purchase_orders p LEFT JOIN po_lines l USING(po_id) WHERE l.po_id IS NULL").fetchone():
            raise ValueError("PO without lines")
        if db.execute("SELECT 1 FROM receipts r JOIN purchase_orders p USING(po_id) WHERE r.receipt_date<p.order_date").fetchone():
            raise ValueError("receipt predates PO")
        if db.execute("SELECT 1 FROM invoice_lines l JOIN invoices i USING(invoice_id) JOIN purchase_orders p USING(po_id) WHERE i.invoice_date<p.order_date").fetchone():
            raise ValueError("invoice predates PO")
        db.execute("INSERT INTO ingestion_runs(manifest_sha256,inserted,unchanged) VALUES(?,?,?)",(digest,inserted,unchanged))
    return {"inserted":inserted,"unchanged":unchanged,"manifest_sha256":digest}

MATCH_SQL = """
SELECT i.invoice_id,i.invoice_date,i.supplier_id,i.supplier_ref,s.name supplier,
l.line_no,l.po_id,l.po_line,l.sku,l.qty,l.unit_cents,p.sku ordered_sku,p.qty ordered_qty,
p.unit_cents ordered_unit_cents,po.supplier_id ordered_supplier,
COALESCE(r.received,0) received,COALESCE(b.billed,0) billed,
(SELECT COUNT(*) FROM invoices x WHERE x.supplier_id=i.supplier_id AND upper(x.supplier_ref)=upper(i.supplier_ref)) reference_count
FROM invoices i JOIN suppliers s USING(supplier_id) JOIN invoice_lines l USING(invoice_id)
JOIN po_lines p ON p.po_id=l.po_id AND p.line_no=l.po_line JOIN purchase_orders po ON po.po_id=l.po_id
LEFT JOIN receipt_totals r ON r.po_id=l.po_id AND r.line_no=l.po_line
LEFT JOIN billed_totals b ON b.po_id=l.po_id AND b.po_line=l.po_line
ORDER BY i.invoice_id,l.line_no
"""
def match(db):
    grouped=defaultdict(list)
    for row in db.execute(MATCH_SQL):
        d=dict(row); flags=[]
        if d["supplier_id"]!=d["ordered_supplier"]: flags.append("SUPPLIER_MISMATCH")
        if d["sku"]!=d["ordered_sku"]: flags.append("SKU_MISMATCH")
        if d["unit_cents"]!=d["ordered_unit_cents"]: flags.append("UNIT_PRICE_MISMATCH")
        if d["reference_count"]>1: flags.append("DUPLICATE_SUPPLIER_REFERENCE")
        if d["received"]==0: flags.append("NO_RECEIPT")
        if d["billed"]>d["received"]: flags.append("BILLED_EXCEEDS_RECEIVED")
        if d["billed"]>d["ordered_qty"]: flags.append("BILLED_EXCEEDS_ORDERED")
        if d["received"]>d["ordered_qty"]: flags.append("OVER_RECEIPT")
        d["flags"]=flags; d["amount_cents"]=d["qty"]*d["unit_cents"]
        grouped[d["invoice_id"]].append(d)
    result=[]
    for iid,lines in grouped.items():
        flags=sorted({f for line in lines for f in line["flags"]})
        snapshot=hashlib.sha256(json.dumps(lines,sort_keys=True).encode()).hexdigest()
        last=db.execute("SELECT * FROM review_events WHERE invoice_id=? ORDER BY event_id DESC LIMIT 1",(iid,)).fetchone()
        status="MATCHED" if not flags else "EXCEPTION"
        if last:
            if last["snapshot"]!=snapshot: status="REVIEW_STALE"
            elif last["decision"]=="release": status="REVIEW_RELEASED"
            else: status="REVIEW_HELD"
        result.append(dict(invoice_id=iid,invoice_date=lines[0]["invoice_date"],supplier=lines[0]["supplier"],supplier_ref=lines[0]["supplier_ref"],amount_cents=sum(l["amount_cents"] for l in lines),flags=flags,status=status,snapshot=snapshot,lines=lines))
    return result

def review(db,iid,decision,reviewer,note):
    if not reviewer.strip() or not note.strip() or len(reviewer)>100 or len(note)>1000: raise ValueError("reviewer and meaningful note required")
    with db:
        db.execute("BEGIN IMMEDIATE")
        r=next((x for x in match(db) if x["invoice_id"]==iid),None)
        if r is None: raise ValueError("unknown invoice")
        if not r["flags"] and r["status"] != "REVIEW_STALE": raise ValueError("no exception or stale review to review")
        db.execute("INSERT INTO review_events(invoice_id,snapshot,decision,reviewer,note) VALUES(?,?,?,?,?)",(iid,r["snapshot"],decision,reviewer.strip(),note.strip()))

def report(db,out):
    from report_xlsx import export
    out=Path(out); out.mkdir(parents=True,exist_ok=True)
    # One consistent SQLite snapshot for exports.
    with db:
        db.execute("BEGIN")
        result=match(db)
        inventory=[dict(x) for x in db.execute("SELECT * FROM inventory_position ORDER BY sku")]
        reviews=[dict(x) for x in db.execute("SELECT * FROM review_events ORDER BY event_id")]
        runs=[dict(x) for x in db.execute("SELECT * FROM ingestion_runs ORDER BY run_id")]
    summary={"invoice_count":len(result),"status_counts":dict(Counter(r["status"] for r in result)),"invoice_total_cents":sum(r["amount_cents"] for r in result),"exception_total_cents":sum(r["amount_cents"] for r in result if r["flags"]),"flags":dict(Counter(f for r in result for f in r["flags"])),"below_reorder_count":sum(r["on_hand"]<=r["reorder_point"] for r in inventory),"ingestion_runs":len(runs),"review_events":len(reviews)}
    payload=dict(summary=summary,invoices=result,inventory=inventory,review_events=reviews,ingestion_runs=runs)
    (out/"report.json").write_text(json.dumps(payload,indent=2)+"\n")
    export(out,payload)
    return summary

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument("--db",required=True,type=Path)
    sub=p.add_subparsers(dest="cmd",required=True)
    i=sub.add_parser("ingest"); i.add_argument("folder")
    r=sub.add_parser("review"); r.add_argument("invoice_id"); r.add_argument("decision",choices=("hold","release")); r.add_argument("--reviewer",required=True); r.add_argument("--note",required=True)
    e=sub.add_parser("report"); e.add_argument("output")
    args=p.parse_args()
    try:
        db=connect(args.db)
        try:
            if args.cmd=="ingest": val=ingest(db,args.folder)
            elif args.cmd=="report": val=report(db,args.output)
            else: review(db,args.invoice_id,args.decision,args.reviewer,args.note); val={"review_recorded":args.invoice_id,"decision":args.decision}
        finally: db.close()
        print(json.dumps(val,indent=2))
    except (ValueError,sqlite3.Error,OSError) as e:
        print(f"Error: {e}",file=sys.stderr); return 1
    return 0

if __name__=="__main__": sys.exit(main())
