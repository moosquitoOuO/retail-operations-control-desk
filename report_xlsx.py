"""Styled Excel snapshot with cached formula results and audit-ready CSVs."""
import csv
from collections import Counter
import xlsxwriter

STATUS_ORDER=["MATCHED","EXCEPTION","REVIEW_HELD","REVIEW_RELEASED","REVIEW_STALE"]

def safe_csv(v):
    return "'"+v if isinstance(v,str) and v.startswith(("=","+","-","@","\t","\r")) else v

def export(out,p):
    wb=xlsxwriter.Workbook(str(out/"operations_dashboard.xlsx"),{"strings_to_formulas":False,"strings_to_urls":False})
    title=wb.add_format({"bold":True,"font_size":24,"font_color":"#10354B"})
    sub=wb.add_format({"font_color":"#526779","font_size":11})
    hd=wb.add_format({"bold":True,"bg_color":"#10354B","font_color":"white","text_wrap":True,"valign":"vcenter"})
    label=wb.add_format({"font_color":"#526779","bold":True})
    num=wb.add_format({"bold":True,"font_size":17,"font_color":"#0D766E","num_format":"0"})
    dollars=wb.add_format({"num_format":'"$"#,##0.00;[Red]("$"#,##0.00)'})
    bigd=wb.add_format({"bold":True,"font_size":17,"font_color":"#0D766E","num_format":'"$"#,##0.00'})
    warning=wb.add_format({"bg_color":"#FDE8C8","font_color":"#9C4216"})
    ok=wb.add_format({"bg_color":"#DDF5EB","font_color":"#086B51"})
    d=wb.add_worksheet("Dashboard"); d.hide_gridlines(2)
    d.set_tab_color("#0D766E")
    d.set_column("A:A",36); d.set_column("B:B",18); d.set_column("C:C",4); d.set_column("D:D",34); d.set_column("E:E",18); d.set_column("F:L",12)
    d.merge_range("A1:L1","Retail Operations | Control Dashboard",title)
    d.merge_range("A2:L2","SYNTHETIC DEMO • CAD, pre-tax • Snapshot only; no payments executed.",sub)
    d.set_row(0,36)
    inv=p["invoices"]; lines=[l for r in inv for l in r["lines"]]
    inventory=p["inventory"]; summary=p["summary"]; end=max(len(inv)+1,2); iend=max(len(inventory)+1,2)
    metrics=[
        ("Invoices in snapshot",f"=COUNTA(Invoices!A2:A{end})",len(inv),num),
        ("Invoice value (CAD)",f"=SUM(Invoices!E2:E{end})",summary["invoice_total_cents"]/100,bigd),
        ("Flagged invoice value (CAD)",f'=SUMIF(Invoices!G2:G{end},"<>",Invoices!E2:E{end})',summary["exception_total_cents"]/100,bigd),
        ("At/below reorder point",f'=COUNTIF(Inventory!H2:H{iend},"REORDER")',summary["below_reorder_count"],num),
    ]
    for n,(caption,formula,value,fmt) in enumerate(metrics):
        r=3+(n//2)*3; c=0 if n%2==0 else 3
        d.write(r,c,caption,label); d.write_formula(r+1,c,formula,fmt,value)
    d.write_row(10,0,["Invoice status","Invoices"],hd)
    for n,status in enumerate(STATUS_ORDER,11):
        d.write(n,0,status)
        d.write_formula(n,1,f'=COUNTIF(Invoices!F2:F{end},A{n+1})',None,summary["status_counts"].get(status,0))
    d.write_row(10,3,["Exception reason (non-exclusive)","Invoices"],hd)
    for n,(flag,count) in enumerate(sorted(summary["flags"].items()),11):
        d.write(n,3,flag); d.write(n,4,count)
    def chart(sheet,cell,kind,categories,values,caption,color):
        ch=wb.add_chart({"type":kind})
        ch.add_series({"name":caption,"categories":categories,"values":values,"fill":{"color":color},"border":{"none":True},"data_labels":{"value":True}})
        ch.set_title({"name":caption}); ch.set_legend({"none":True}); ch.set_style(10)
        ch.set_chartarea({"border":{"none":True}}); ch.set_plotarea({"border":{"none":True}})
        ch.set_size({"width":520,"height":310})
        sheet.insert_chart(cell,ch)
    chart(d,"A23","column",["Dashboard",11,0,15,0],["Dashboard",11,1,15,1],"Invoice workflow status","#0D766E")
    if summary["flags"]:
        chart(d,"F23","bar",["Dashboard",11,3,10+len(summary["flags"]),3],["Dashboard",11,4,10+len(summary["flags"]),4],"Exceptions by reason","#D97706")
    d.merge_range("A41:L41","Flagged invoices include reviewed releases; one invoice may have several reasons.",sub)
    d.merge_range("A42:L42","Regenerate from the CLI after reviewing or ingesting data. Editing this workbook does not update SQLite.",sub)
    d.freeze_panes(3,0)

    def table(name,heads,rows,currency_cols=()):
        sh=wb.add_worksheet(name); sh.hide_gridlines(2); sh.freeze_panes(1,0); sh.set_row(0,30)
        for c,h in enumerate(heads): sh.write(0,c,h,hd)
        for r,row in enumerate(rows,1):
            for c,v in enumerate(row):
                if v is not None: sh.write(r,c,v,dollars if c in currency_cols else None)
        if rows: sh.autofilter(0,0,len(rows),len(heads)-1)
        for n,h in enumerate(heads):
            maxlen=max([len(str(row[n])) for row in rows]+[len(h)])
            sh.set_column(n,n,min(60,max(13,maxlen+2)))
        with (out/(name.lower().replace(" ","_")+".csv")).open("w",encoding="utf-8-sig",newline="") as f:
            w=csv.writer(f); w.writerow(heads); w.writerows([[safe_csv(f"{v:.2f}" if n in currency_cols else v) for n,v in enumerate(row)] for row in rows])
        return sh

    sh=table("Invoices",["Invoice","Date","Supplier","Supplier reference","Amount (CAD)","Status","Flags","Snapshot SHA-256"],[[r["invoice_id"],r["invoice_date"],r["supplier"],r["supplier_ref"],r["amount_cents"]/100,r["status"],"; ".join(r["flags"]),r["snapshot"]] for r in inv],(4,))
    sh.set_column("G:G",48); sh.set_column("H:H",34)
    if inv:
        sh.conditional_format(1,5,len(inv),5,{"type":"text","criteria":"containing","value":"EXCEPTION","format":warning})
        sh.conditional_format(1,5,len(inv),5,{"type":"text","criteria":"containing","value":"MATCHED","format":ok})
    table("Match Detail",["Invoice","Invoice line","PO","PO line","Invoice SKU","PO SKU","Invoice qty","PO qty","All receipts qty","All billed qty","Invoice unit CAD","PO unit CAD","Line total CAD","Invoice supplier","PO supplier","Line flags"],[[l["invoice_id"],l["line_no"],l["po_id"],l["po_line"],l["sku"],l["ordered_sku"],l["qty"],l["ordered_qty"],l["received"],l["billed"],l["unit_cents"]/100,l["ordered_unit_cents"]/100,l["amount_cents"]/100,l["supplier_id"],l["ordered_supplier"],"; ".join(l["flags"])] for l in lines],(10,11,12))
    rows=[[r["sku"],r["name"],r["opening_qty"],r["received"],r["sold"],r["on_hand"],r["reorder_point"],"REORDER" if r["on_hand"]<=r["reorder_point"] else "OK"] for r in inventory]
    s=table("Inventory",["SKU","Product","Opening","Received","Sold","On hand","Reorder point","Action"],rows)
    for j,row in enumerate(rows,1):
        s.write_formula(j,5,f"=C{j+1}+D{j+1}-E{j+1}",None,row[5])
        s.write_formula(j,7,f'=IF(F{j+1}<=G{j+1},"REORDER","OK")',None,row[7])
    if rows:
        s.conditional_format(1,7,len(rows),7,{"type":"text","criteria":"containing","value":"REORDER","format":warning})
        c=wb.add_chart({"type":"column"})
        for col,color in [(5,"#0D766E"),(6,"#D97706")]:
            c.add_series({"name":["Inventory",0,col],"categories":["Inventory",1,0,len(rows),0],"values":["Inventory",1,col,len(rows),col],"fill":{"color":color}})
        c.set_title({"name":"On hand versus reorder point"}); c.set_y_axis({"name":"Units"}); s.insert_chart("A9",c)
    table("Reviews",["Event","UTC Recorded","Invoice","Snapshot SHA-256","Decision","Reviewer","Note"],[[r[k] for k in ("event_id","event_at","invoice_id","snapshot","decision","reviewer","note")] for r in p["review_events"]])
    table("Ingestion",["Run","UTC Recorded","Manifest SHA-256","Inserted","Unchanged"],[[r[k] for k in ("run_id","event_at","manifest_sha256","inserted","unchanged")] for r in p["ingestion_runs"]])
    wb.close()
