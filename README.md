# Retail Operations Control Desk
[![Local pipeline checks](https://github.com/moosquitoOuO/retail-operations-control-desk/actions/workflows/ci.yml/badge.svg)](https://github.com/moosquitoOuO/retail-operations-control-desk/actions/workflows/ci.yml)

**Python • SQLite • Excel | local, synthetic portfolio project**

An office-operations workflow that turns fictional supplier/retail CSV files into a reconciled invoice queue, inventory report and auditable Excel pack. It separates purchase-order authority, goods receipt and supplier billing. It does not connect to an ERP, authorize payments, or claim real savings.

## Deliverable
Open [operations_dashboard.xlsx](outputs/operations_dashboard.xlsx) first. It includes a dashboard, formula-backed totals and inventory calculations, three charts, invoice-level queue, line-level matching evidence, review logs, and ingestion logs. Every detail sheet is also exported to CSV, and report.json retains integer cents plus nested evidence. The bundled SQLite snapshot can be queried independently.

## Run locally (Python 3.10+)
Create a virtual environment and install the two open-source dependencies. No API keys or paid services are required.
```sh
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
python generate_demo.py
python ops.py --db demo.sqlite ingest data/demo
python ops.py --db demo.sqlite ingest data/demo
python ops.py --db demo.sqlite report my_report
python ops.py --db demo.sqlite review I03 hold --reviewer trainee --note "Short receipt; request delivery documentation"
python ops.py --db demo.sqlite report my_report
python -m unittest discover -s tests -v
```
Use a new database filename for a clean run. The sample in outputs/ contains an explicit illustrative hold and release, not a financial transaction. Excel is optional; LibreOffice or any XLSX viewer may be used, though visual rendering was not verified in a desktop spreadsheet application.

## Architecture
```text
8 CSV files -> exact header + typed validation -> atomic ingestion -> SQLite
             SHA-256 manifest                   FK / PK / CHECK
SQLite views + PO/invoice/receipt JOIN -> per-line exception rules -> invoice queue
                                      -> inventory position view
review CLI -> append-only review events with evidence snapshot hash
all report queries in one read snapshot -> XLSX + CSV + JSON
```

### Data model
- Suppliers, products (opening stock/reorder points).
- Purchase orders + key (PO, line), approved quantity/price/SKU.
- Receipts keyed by delivery line identifier, referencing PO line.
- Invoices keyed by internal ID, plus supplier-specific reference; line items reference PO lines.
- Sales shipment rows, assumed fulfilled. All quantities are whole units.
- Ingestion run manifest digest and counters; append-only review history with UTC timestamp, reviewer, note, snapshot SHA-256.
- SQLite views: receipt totals, billed totals, inventory position.

### Validation and matching rules
Money is parsed using Decimal into integer CAD cents (no binary floating-point arithmetic in the matching engine). Prices and totals are pre-tax; exact-cent matching, zero tolerances. Every CSV batch is loaded atomically; malformed input, unknown references, changed existing IDs, invoice/PO without lines, and impossible pre-PO dates reject the batch. Exact repeats skip entity writes; ingestion attempts are separately logged after successful commits. Existing entities are not silently corrected. A changed receipt must be a new, uniquely identified delivery line.

For each invoice line, compare SKU and supplier to PO, unit price to PO, all billed quantity for the PO line to cumulative ordered and received quantities. Missing receipts and over-receipts are flagged; duplicate supplier invoice references (case-insensitive) are flagged on both invoices. Partially billed orders may match if cumulative quantities are within receipts/PO. If any line has a flag, the entire invoice is an exception. All invoices sharing an overbilled line are conservatively held, rather than guessing which supplier invoice to prioritize. Snapshot hashes cover the evidence in the matching result. New evidence that changes a previously reviewed invoice yields REVIEW_STALE, even if the underlying error has cleared; an explicit new review is required.

Inventory = opening + all received − fulfilled sales. Values at/below the reorder point are labeled REORDER. This is a simple stock position, not a demand forecast or order recommendation quantity.

### Workflow status and meaning
MATCHED = no flags. EXCEPTION = flags awaiting review. REVIEW_HELD / REVIEW_RELEASED = human-entered review for the exact snapshot; original flags remain visible. REVIEW_STALE = latest review no longer matches evidence. No status performs a payment, posts a journal entry, or substitutes for a real supervisor's approval.

### Demo results (deterministic fixture)
| Measure | Observed |
|---|---:|
| Source records inserted | 83 |
| Identical replay inserted | 0 (83 unchanged) |
| Invoice lines | 16 |
| Invoice documents | 15 |
| Matched (no flags) | 4 |
| Flagged documents | 11 |
| Total invoice value | CAD 544.65 |
| Flagged invoice face value | CAD 345.65 |
| SKU positions at/below reorder point | 2 |
| Review events in bundled snapshot | 2 |
| CLI regression suite | 10 tests |

Flagged face value is **not** overpayment, loss, savings, or prevented loss. Sample statuses after review: 4 MATCHED, 9 EXCEPTION, 1 REVIEW_HELD, 1 REVIEW_RELEASED. Reason counts overlap.

### Query it yourself
```sql
SELECT * FROM inventory_position ORDER BY sku;
SELECT p.po_id,p.line_no,p.qty AS ordered,
       COALESCE(r.received,0) AS received,
       COALESCE(b.billed,0) AS billed
FROM po_lines p
LEFT JOIN receipt_totals r USING(po_id,line_no)
LEFT JOIN billed_totals b ON b.po_id=p.po_id AND b.po_line=p.line_no;
```
Use Python's built-in sqlite3 or a local SQLite GUI. The matching engine's actual JOIN is in ops.py.

## Five-minute interview demo
1. 0:00–0:45: Describe the invoice control problem and the three distinct source documents. Stress fictional data.
2. 0:45–1:30: Run ingest twice in a fresh DB. Show 83 inserted then 0 on replay; show SQL PK/FK enforcement in schema.sql.
3. 1:30–2:30: Open the report workbook. Compare I01's split receipts (20+30), I03's short receipt (35 vs 60), and I04's unit-price discrepancy (0.95 vs 0.75).
4. 2:30–3:30: Show cumulative double-billing I12/I13 (7+7 against 10); inspect duplicate references I10/I11 and I14's multi-line exception.
5. 3:30–4:15: Run the review CLI, regenerate the report, and inspect the timestamp/note/hash. Show two review events or explain how evidence changes invalidate the last review.
6. 4:15–5:00: Show reorder positions, one of the SQL views and test results. Say what production controls are missing.

## Boundaries / production considerations
This is an educational local snapshot, not a production AP or inventory system. Receipts are evaluated as of report run, not invoice-date cutoffs. No tax, discounts, shipping, negative receipts, returns, credits, currency conversion, partial release, user authentication, enforced role separation, real approvals, reconciliation against a general ledger, or ERP integration. Reviewer ID is an entered label, not verified identity. SQLite/history is not tamper-proof; source file manifest hashes are provenance hints, not signatures. Spreadsheet formulas have cached values and chart definitions verified by openpyxl, but no physical Excel/LibreOffice rendering or recalculation was performed. Whole units and nonnegative sales/receipts only; negative stock is possible and highlighted as a reorder signal. Exact duplicate keys are idempotent; distinct IDs for the same physical delivery require upstream verification. Output is static, and editing it will not change database records. Amounts in the spreadsheet are display dollars, while JSON/database calculations preserve exact cents. Invoice reference normalization is case-insensitive only.

## Résumé examples (use only after running and explaining it personally)
- Built and demonstrated a local Python/SQLite three-way matching pipeline with atomic CSV ingestion, duplicate detection, and auditable exception review on fictional supplier invoices.
- Generated Excel operations reports with formula-backed KPIs, charts, and CSV/JSON exports; validated a synthetic 83-record dataset and tested repeat ingestion and quantity/price mismatches through the CLI.

Avoid claiming employer deployment, payments processed, actual savings, or authorship of any component you cannot explain. This starter project was AI-assisted.

## Automated verification
The repository includes a push/pull-request GitHub Actions workflow that runs the CLI regression suite and a separate fresh end-to-end smoke test on public Ubuntu runners (Python 3.10 and 3.12). It uses only the checked-in fictional data, no secrets, external production systems or scheduled runs. To run its checks locally:
```sh
python -m unittest discover -s tests -v
python scripts/verify_demo.py
```
The smoke test creates a temporary database, asserts first-load and replay counts, checks financial totals in integer cents, verifies SQLite integrity, and independently opens the newly generated XLSX to inspect sheet structure, formulas, cached values and charts. The [verified hosted GitHub Actions run #51517180885](https://github.com/moosquitoOuO/retail-operations-control-desk/actions/runs/51517180885) completed successfully for commit `17384a5674fd821b939d51a15fe21c9e0a4843bb` on both Python 3.10 and 3.12. The regression suite (10 tests per version) and fresh CLI pipeline, replay, SQLite integrity and XLSX structural checks passed. The badge reflects the workflow's current status; the linked run is historical evidence for that exact revision. This does not establish desktop Excel rendering, production effectiveness, or the portfolio owner's personal demonstration of the project.
