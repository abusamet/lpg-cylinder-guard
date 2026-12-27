# Automation workflow — daily cylinder audit

1. Export/refresh `cylinders.csv` and `movements.csv` from the shop sheet
   at closing time. Keep the files private; never commit them.
2. Run:
   `python -m lpg_cylinder_guard audit --cylinders cylinders.csv --movements movements.csv --max-price-per-kg <current cap> --deposit-per-cylinder <your deposit> --format json --strict`
3. Exit code 2 (critical flag) → alert the owner immediately with the
   quarantine list before the shop opens next morning.
4. Send the EN/BN drafts only after a human reviews names and amounts.
5. Weekly: chase STALE_HOLDING customers and clear DEPOSIT_REFUND_DUE.
6. Monthly: update `--max-price-per-kg` when the regulator revises the
   price, and schedule re-tests for RETEST_DUE_SOON cylinders.
