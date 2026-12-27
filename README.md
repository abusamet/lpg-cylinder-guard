<p align="center"><img src="assets/banner.svg" alt="lpg-cylinder-guard banner" width="100%"></p>

<h1 align="center">lpg-cylinder-guard</h1>

<p align="center"><strong>Which cylinders are unsafe, who holds your empties, and whose deposit does not match — one offline audit for Bangladeshi LPG retailers.</strong></p>

<p align="center">
  <img src="https://img.shields.io/badge/license-MIT-blue" alt="License MIT">
  <img src="https://img.shields.io/github/actions/workflow/status/abusamet/lpg-cylinder-guard/ci.yml?branch=main&label=CI" alt="CI">
  <img src="https://img.shields.io/badge/version-0.1.0-informational" alt="Version 0.1.0">
  <img src="https://img.shields.io/badge/python-3.9%2B-yellow" alt="Python 3.9+">
  <img src="https://img.shields.io/badge/PRs-welcome-brightgreen" alt="PRs welcome">
</p>

## Why this exists

An LPG shop counts two things, not one: **money and cylinders**. A normal
sales book shows the taka but not how many empties sit in customers' homes,
whether the deposit taken matches the cylinders held, or whether a cylinder
on the shelf is past its re-test date, dented, rusted, unsealed, or
underweight. In December 2026 Bangladesh's energy regulator (BERC) directed
LPG companies and retailers toward QR/barcode traceability, electronic
billing and receipts, displayed manufacture/re-test dates and empty weight,
and proper sales and cylinder-distribution records — exactly the records
this tool audits. Existing options are paid POS suites; this is a free,
offline, dependency-free auditor that works from the two CSV sheets a
retailer already keeps, and it never invents a regulated price: the price
cap is supplied by you.

## Key features

- **Safety quarantine list** — re-test overdue / due soon / missing date,
  damaged (dent, rust, leak, crack…) but not quarantined, broken seal on a
  full cylinder, and an unsafe cylinder that was sold anyway.
- **Underweight check** — gross weight vs empty weight + gas size, with a
  configurable tolerance, so short-filled cylinders surface before a
  customer complains.
- **Two-balance reconciliation** — per customer: cylinders held
  (package/refill out − empties returned), deposit held vs expected,
  refund due, over-refunded deposit, money due / overpaid.
- **Record hygiene** — missing and duplicate receipt numbers, duplicate
  movement/cylinder IDs, unknown cylinders, refill with no empty returned
  the same day, brand-mismatched returns, stale holdings.
- **Price-cap flag** — sales above your own `--max-price-per-kg` cap are
  flagged with the excess in taka. No cap supplied, no flag: the tool
  hardcodes no regulated price.
- **Actionable output** — text, JSON, or CSV report; English/Bangla
  customer message drafts with masked phone numbers; `--strict` exits 2
  on any critical flag for daily automation.

## Architecture

<p align="center"><img src="assets/architecture.svg" alt="architecture diagram" width="100%"></p>

`cylinders.csv` (one row per cylinder: brand, size, status, manufacture and
re-test dates, empty/gross weight, seal, condition) and `movements.csv`
(one row per package, refill, empty return, or deposit refund) feed a pure
standard-library audit engine. Safety flags come from the cylinder sheet;
holdings, deposits, and money due are reconciled from movements; the
report renders as text, JSON, or CSV. No network, no keys, no database.

## Quick start

```bash
git clone https://github.com/abusamet/lpg-cylinder-guard.git
cd lpg-cylinder-guard
python -m lpg_cylinder_guard audit \
  --cylinders examples/cylinders.csv \
  --movements examples/movements.csv \
  --as-of 2026-12-28 --max-price-per-kg 177.92 --deposit-per-cylinder 1500
```

Verified output on the bundled fictional examples:

```text
LPG cylinder guard audit - as of 2026-12-28
Stock: empty=1, full=4, with_customer=1
Cylinders with customers: 3 | Deposit held: Tk 2000 | Money due: Tk 200

[CRITICAL] DAMAGED_NOT_QUARANTINED CYL-004 - condition/status says 'rusted base' but status is not quarantine
[CRITICAL] RETEST_OVERDUE CYL-001 - re-test was due 2026-02-01 (330 days ago); quarantine until tested
[CRITICAL] RETEST_OVERDUE CYL-004 - re-test was due 2025-09-01 (483 days ago); quarantine until tested
[CRITICAL] SEAL_BROKEN CYL-003 - full cylinder with broken/missing seal; do not sell
[WARNING] DEPOSIT_REFUND_DUE Demo Customer Three - no cylinders held but Tk 500 deposit still held
[WARNING] DEPOSIT_SHORTFALL Demo Customer Four - holds 1 cylinder(s), deposit held Tk 0, expected Tk 1500
[WARNING] DEPOSIT_SHORTFALL Demo Customer Two - holds 1 cylinder(s), deposit held Tk 0, expected Tk 1500
[WARNING] MISSING_RECEIPT M-002 - sale to Demo Customer Two has no receipt number
[WARNING] MONEY_DUE Demo Customer Two - Tk 200 still due (gas + delivery + deposit - paid)
[WARNING] NO_RETEST_DATE CYL-006 - no re-test due date recorded; traceability record incomplete
[WARNING] OVERCHARGE M-002 - gas price Tk 2200 above your cap Tk 2135.04 for 12.00 kg
[WARNING] OVERCHARGE M-005 - gas price Tk 1000 above your cap Tk 978.56 for 5.50 kg
[WARNING] UNDERWEIGHT CYL-002 - gross 24.90 kg vs expected 26.00 kg (empty 14.00 + 12.00 kg gas); short 1.10 kg
[INFO] EMPTY_PENDING M-002 - refill with no empty_return recorded the same day for Demo Customer Two
[INFO] STALE_HOLDING Demo Customer Four - holding 1 cylinder(s), no movement for 149 days
```

Useful options: `--format json|csv`, `--strict` (exit 2 on critical flags),
`--weight-tolerance-kg`, `--stale-days`. Run the tests with
`python -m unittest discover -s tests -v` (30 tests, no dependencies).

### Your sheets

`cylinders.csv` columns: `cylinder_id, brand, size_kg, status`
(`full`/`empty`/`with_customer`/`quarantine`), `manufacture_date,
retest_due_date, empty_weight_kg, gross_weight_kg, seal_ok, condition`.

`movements.csv` columns: `movement_id, date, customer_id, customer_name,
phone, cylinder_id, type` (`package`/`refill`/`empty_return`/
`deposit_refund`), `gas_price, deposit_taken, deposit_refunded,
delivery_charge, paid, receipt_no`. Record the empty coming back as its
own `empty_return` row — that is what makes holdings reconcile.

## Agentic prompts & automation

- [`prompts/system_agent.md`](prompts/system_agent.md) — system prompt for
  an assistant that turns the JSON report into a quarantine list, chase
  list, and customer drafts, with safety-first rules.
- [`prompts/automation_workflow.md`](prompts/automation_workflow.md) —
  daily closing-time audit workflow using `--strict` exit codes.

## Honest limitations

- It audits records; it cannot weigh a cylinder, read a QR code, or verify
  a re-test actually happened. Garbage rows in, garbage flags out.
- The price cap and expected deposit are yours to supply and keep current;
  the tool ships no regulated price table.
- It is an auditor, not a POS or accounting system: no invoicing, stock
  valuation, or van settlement.

## Roadmap

- Optional QR/barcode cylinder ID import from scanner exports.
- Van-trip settlement sheet (full out, empties + cash back).
- Bangla column-header aliases for shop sheets.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Sample data must stay fictional;
never commit real customer records.

## License

MIT — see [LICENSE](LICENSE). Copyright (c) 2026 Abu Samet Ibna Haque.
