"""Generate the deterministic fictional dataset. Amounts use CAD dollars in CSV."""
from pathlib import Path
import csv

OUT = Path(__file__).parent / "data/demo"
def write(name, columns, rows):
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / f"{name}.csv").open("w", newline="", encoding="utf-8") as f:
        w=csv.writer(f); w.writerow(columns.split(",")); w.writerows(rows)

write("suppliers","supplier_id,name",[("S01","Northwind Stationery (fictional)"),("S02","Cedar Coast Packaging (fictional)"),("S03","Orchard Shelf Supply (fictional)")])
write("products","sku,name,opening_qty,reorder_point",[("A","Notebook",30,15),("B","Mailing box",10,20),("C","Shelf label",20,15),("D","Paper bag",0,10)])
cases=[
# po, supplier, sku, qty, price, receipts individually, invoice supplier/ref, sku,qty,price
("P01","S01","A",50,"2.35",[20,30],"S01","REF01","A",50,"2.35"),
("P02","S02","B",40,"1.10",[40],"S02","REF02","B",40,"1.10"),
("P03","S02","B",60,"1.10",[35],"S02","REF03","B",60,"1.10"), # short receipt
("P04","S03","C",30,"0.75",[30],"S03","REF04","C",30,"0.95"), # price
("P05","S01","A",20,"2.35",[20],"S02","REF05","A",20,"2.35"), # supplier
("P06","S03","D",50,"0.25",[],"S03","REF06","D",50,"0.25"), # no receipts
("P07","S01","A",10,"2.35",[15],"S01","REF07","A",15,"2.35"), # exceeds PO
("P08","S02","B",25,"1.10",[25],"S02","REF08","D",25,"1.10"), # SKU
("P09","S03","C",50,"0.75",[50],"S03","REF09","C",25,"0.75"), # partial invoice with balance
("P10","S01","A",20,"2.35",[20],"S01","REF10","A",20,"2.35"),
("P11","S01","A",20,"2.35",[20],"S01","REF10","A",20,"2.35"), # duplicate supplier invoice ref
("P12","S02","B",10,"1.10",[10],"S02","REF12","B",7,"1.10"),
]
pos=[]; pol=[]; rec=[]; inv=[]; il=[]
for n,(po,sup,sku,qty,price,receipts,isu,ref,isk,iq,ip) in enumerate(cases,1):
    month=10 if n<=6 else 11
    pos.append((po,sup,f"2026-{month}-01"))
    pol.append((po,1,sku,qty,price))
    for i,r in enumerate(receipts,1): rec.append((f"R{n:02}-{i}",po,1,f"2026-{month}-0{1+i}",r))
    iid=f"I{n:02}"
    inv.append((iid,isu,ref,f"2026-{month}-05"))
    il.append((iid,1,po,1,isk,iq,ip))
# cumulative billed 14 > ordered/received 10; hold both rather than choose one
inv.append(("I13","S02","REF13","2026-11-06")); il.append(("I13",1,"P12",1,"B",7,"1.10"))
# One invoice with two PO lines, second price mismatch: hold whole invoice.
pos.append(("P14","S03","2026-11-07"))
pol.extend([("P14",1,"C",10,"0.75"),("P14",2,"D",40,"0.25")])
rec.extend([("R14-1","P14",1,"2026-11-08",10),("R14-2","P14",2,"2026-11-08",40)])
inv.append(("I14","S03","REF14","2026-11-09")); il.extend([("I14",1,"P14",1,"C",10,"0.75"),("I14",2,"P14",2,"D",40,"0.30")])
# second invoice for P09 fits remaining quantity
inv.append(("I15","S03","REF15","2026-11-10")); il.append(("I15",1,"P09",1,"C",25,"0.75"))
write("purchase_orders","po_id,supplier_id,order_date",pos)
write("po_lines","po_id,line_no,sku,qty,unit_price",pol)
write("receipts","receipt_id,po_id,line_no,receipt_date,qty",rec)
write("invoices","invoice_id,supplier_id,supplier_ref,invoice_date",inv)
write("invoice_lines","invoice_id,line_no,po_id,po_line,sku,qty,unit_price",il)
write("sales","sale_id,sale_date,sku,qty",[("SO01","2026-11-11","A",70),("SO02","2026-11-11","B",115),("SO03","2026-11-12","C",87),("SO04","2026-11-13","D",35)])
