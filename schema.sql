PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS suppliers (supplier_id TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS products (sku TEXT PRIMARY KEY, name TEXT NOT NULL, opening_qty INTEGER NOT NULL CHECK(opening_qty>=0), reorder_point INTEGER NOT NULL CHECK(reorder_point>=0));
CREATE TABLE IF NOT EXISTS purchase_orders (po_id TEXT PRIMARY KEY, supplier_id TEXT NOT NULL REFERENCES suppliers, order_date TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS po_lines (po_id TEXT REFERENCES purchase_orders, line_no INTEGER CHECK(line_no>0), sku TEXT NOT NULL REFERENCES products, qty INTEGER NOT NULL CHECK(qty>0), unit_cents INTEGER NOT NULL CHECK(unit_cents>=0), PRIMARY KEY(po_id,line_no));
CREATE TABLE IF NOT EXISTS receipts (receipt_id TEXT PRIMARY KEY, po_id TEXT NOT NULL, line_no INTEGER NOT NULL, receipt_date TEXT NOT NULL, qty INTEGER NOT NULL CHECK(qty>0), FOREIGN KEY(po_id,line_no) REFERENCES po_lines);
CREATE TABLE IF NOT EXISTS invoices (invoice_id TEXT PRIMARY KEY, supplier_id TEXT NOT NULL REFERENCES suppliers, supplier_ref TEXT NOT NULL, invoice_date TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS invoice_lines (invoice_id TEXT REFERENCES invoices,line_no INTEGER CHECK(line_no>0),po_id TEXT NOT NULL,po_line INTEGER NOT NULL,sku TEXT NOT NULL REFERENCES products,qty INTEGER NOT NULL CHECK(qty>0),unit_cents INTEGER NOT NULL CHECK(unit_cents>=0),PRIMARY KEY(invoice_id,line_no),FOREIGN KEY(po_id,po_line) REFERENCES po_lines);
CREATE TABLE IF NOT EXISTS sales (sale_id TEXT PRIMARY KEY, sale_date TEXT NOT NULL, sku TEXT NOT NULL REFERENCES products, qty INTEGER NOT NULL CHECK(qty>0));
CREATE TABLE IF NOT EXISTS ingestion_runs(run_id INTEGER PRIMARY KEY, event_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, manifest_sha256 TEXT NOT NULL, inserted INTEGER NOT NULL, unchanged INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS review_events (event_id INTEGER PRIMARY KEY, event_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, invoice_id TEXT NOT NULL REFERENCES invoices, snapshot TEXT NOT NULL, decision TEXT NOT NULL CHECK(decision IN ('hold','release')), reviewer TEXT NOT NULL, note TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_receipts_po ON receipts(po_id,line_no);
CREATE INDEX IF NOT EXISTS idx_invoice_lines_po ON invoice_lines(po_id,po_line);
CREATE INDEX IF NOT EXISTS idx_review_invoice ON review_events(invoice_id,event_id);
-- Exact duplicate supplier references remain visible for investigation.
CREATE VIEW IF NOT EXISTS receipt_totals AS SELECT po_id,line_no,SUM(qty) received FROM receipts GROUP BY po_id,line_no;
CREATE VIEW IF NOT EXISTS billed_totals AS SELECT po_id,po_line,SUM(qty) billed FROM invoice_lines GROUP BY po_id,po_line;
CREATE VIEW IF NOT EXISTS inventory_position AS
WITH incoming AS(SELECT p.sku,SUM(r.qty) received FROM receipts r JOIN po_lines p USING(po_id,line_no) GROUP BY p.sku),
outgoing AS(SELECT sku,SUM(qty) sold FROM sales GROUP BY sku)
SELECT p.sku,p.name,p.opening_qty,COALESCE(i.received,0) received,COALESCE(o.sold,0) sold,
p.opening_qty+COALESCE(i.received,0)-COALESCE(o.sold,0) on_hand,p.reorder_point
FROM products p LEFT JOIN incoming i USING(sku) LEFT JOIN outgoing o USING(sku);
