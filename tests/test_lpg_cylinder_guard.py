# SPDX-License-Identifier: MIT
import json
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from lpg_cylinder_guard import audit, load_cylinders, load_movements, mask_phone, render_csv, render_json, render_text
from lpg_cylinder_guard.cli import main
from lpg_cylinder_guard.core import Cylinder, Movement

ROOT = Path(__file__).resolve().parents[1]
AS_OF = date(2026, 12, 28)


def cyl(**kw):
    base = dict(cylinder_id="CYL-1", brand="BrandA", size_kg=12.0, status="full",
                retest_due_date=date(2028, 1, 1), empty_weight_kg=14.0,
                gross_weight_kg=26.0, seal_ok=True, condition="good")
    base.update(kw)
    return Cylinder(**base)


def mv(**kw):
    base = dict(movement_id="M-1", day=date(2026, 12, 1), customer_id="C-1",
                customer_name="Demo", phone="01710000001", cylinder_id="CYL-1",
                kind="package", gas_price=Decimal("2100"), deposit_taken=Decimal("1500"),
                paid=Decimal("3600"), receipt_no="R-1")
    base.update(kw)
    return Movement(**base)


def codes(result):
    return {f.code for f in result.flags}


class CylinderSafetyTests(unittest.TestCase):
    def test_clean_cylinder_no_flags(self):
        self.assertEqual(audit([cyl()], [], as_of=AS_OF).flags, [])

    def test_retest_overdue_critical(self):
        r = audit([cyl(retest_due_date=date(2026, 1, 1))], [], as_of=AS_OF)
        self.assertIn("RETEST_OVERDUE", codes(r))
        self.assertTrue(r.critical)

    def test_retest_due_soon(self):
        r = audit([cyl(retest_due_date=date(2027, 2, 1))], [], as_of=AS_OF)
        self.assertIn("RETEST_DUE_SOON", codes(r))

    def test_no_retest_date(self):
        self.assertIn("NO_RETEST_DATE", codes(audit([cyl(retest_due_date=None)], [], as_of=AS_OF)))

    def test_quarantined_skips_safety_flags(self):
        r = audit([cyl(status="quarantine", retest_due_date=date(2020, 1, 1), condition="rusted")], [], as_of=AS_OF)
        self.assertEqual(r.flags, [])

    def test_damaged_not_quarantined(self):
        r = audit([cyl(status="empty", condition="dented body")], [], as_of=AS_OF)
        self.assertIn("DAMAGED_NOT_QUARANTINED", codes(r))

    def test_seal_broken(self):
        self.assertIn("SEAL_BROKEN", codes(audit([cyl(seal_ok=False)], [], as_of=AS_OF)))

    def test_underweight_beyond_tolerance(self):
        r = audit([cyl(gross_weight_kg=24.9)], [], as_of=AS_OF)
        self.assertIn("UNDERWEIGHT", codes(r))

    def test_weight_within_tolerance_ok(self):
        self.assertNotIn("UNDERWEIGHT", codes(audit([cyl(gross_weight_kg=25.8)], [], as_of=AS_OF)))

    def test_duplicate_cylinder(self):
        self.assertIn("DUPLICATE_CYLINDER", codes(audit([cyl(), cyl()], [], as_of=AS_OF)))


class MovementTests(unittest.TestCase):
    def test_package_holding_and_deposit_ok(self):
        r = audit([cyl(status="with_customer")], [mv()], as_of=AS_OF,
                  deposit_per_cylinder=Decimal("1500"))
        self.assertEqual(r.customers[0].holding, 1)
        self.assertNotIn("DEPOSIT_SHORTFALL", codes(r))
        self.assertNotIn("MONEY_DUE", codes(r))

    def test_deposit_shortfall(self):
        r = audit([cyl()], [mv(deposit_taken=Decimal("500"), paid=Decimal("2600"))],
                  as_of=AS_OF, deposit_per_cylinder=Decimal("1500"))
        flag = [f for f in r.flags if f.code == "DEPOSIT_SHORTFALL"][0]
        self.assertEqual(flag.taka, Decimal("1000"))

    def test_refund_due_when_nothing_held(self):
        rows = [mv(), mv(movement_id="M-2", kind="empty_return", gas_price=Decimal("0"),
                         deposit_taken=Decimal("0"), paid=Decimal("0"), receipt_no="R-2")]
        self.assertIn("DEPOSIT_REFUND_DUE", codes(audit([cyl()], rows, as_of=AS_OF)))

    def test_over_refunded_deposit_critical(self):
        rows = [mv(kind="deposit_refund", gas_price=Decimal("0"), deposit_taken=Decimal("0"),
                   deposit_refunded=Decimal("2000"), paid=Decimal("-2000"))]
        r = audit([cyl()], rows, as_of=AS_OF)
        self.assertIn("DEPOSIT_OVER_REFUNDED", codes(r))

    def test_money_due_and_overpaid(self):
        due = audit([cyl()], [mv(paid=Decimal("3000"))], as_of=AS_OF)
        self.assertIn("MONEY_DUE", codes(due))
        over = audit([cyl()], [mv(paid=Decimal("4000"))], as_of=AS_OF)
        self.assertIn("OVERPAID", codes(over))

    def test_missing_and_duplicate_receipt(self):
        rows = [mv(receipt_no=""), mv(movement_id="M-2", receipt_no="R-9"),
                mv(movement_id="M-3", receipt_no="R-9")]
        got = codes(audit([cyl()], rows, as_of=AS_OF))
        self.assertIn("MISSING_RECEIPT", got)
        self.assertIn("DUPLICATE_RECEIPT", got)

    def test_duplicate_movement(self):
        self.assertIn("DUPLICATE_MOVEMENT", codes(audit([cyl()], [mv(), mv()], as_of=AS_OF)))

    def test_unknown_cylinder_and_type(self):
        got = codes(audit([cyl()], [mv(cylinder_id="CYL-X"), mv(movement_id="M-2", kind="swap")], as_of=AS_OF))
        self.assertIn("UNKNOWN_CYLINDER", got)
        self.assertIn("UNKNOWN_MOVEMENT_TYPE", got)

    def test_unsafe_cylinder_sold(self):
        r = audit([cyl(retest_due_date=date(2026, 1, 1))], [mv()], as_of=AS_OF)
        self.assertIn("UNSAFE_CYLINDER_SOLD", codes(r))

    def test_overcharge_against_user_cap(self):
        r = audit([cyl()], [mv(gas_price=Decimal("2200"), paid=Decimal("3700"))], as_of=AS_OF,
                  max_price_per_kg=Decimal("177.92"))
        flag = [f for f in r.flags if f.code == "OVERCHARGE"][0]
        self.assertGreater(flag.taka, Decimal("0"))

    def test_no_cap_no_overcharge(self):
        r = audit([cyl()], [mv(gas_price=Decimal("9999"), paid=Decimal("11499"))], as_of=AS_OF)
        self.assertNotIn("OVERCHARGE", codes(r))

    def test_refill_without_empty_pending(self):
        r = audit([cyl()], [mv(kind="refill", deposit_taken=Decimal("0"), paid=Decimal("2100"))], as_of=AS_OF)
        self.assertIn("EMPTY_PENDING", codes(r))

    def test_refill_with_same_day_return_ok(self):
        rows = [mv(kind="refill", deposit_taken=Decimal("0"), paid=Decimal("2100")),
                mv(movement_id="M-2", kind="empty_return", gas_price=Decimal("0"),
                   deposit_taken=Decimal("0"), paid=Decimal("0"), receipt_no="R-2")]
        self.assertNotIn("EMPTY_PENDING", codes(audit([cyl()], rows, as_of=AS_OF)))

    def test_negative_holding(self):
        rows = [mv(kind="empty_return", gas_price=Decimal("0"), deposit_taken=Decimal("0"),
                   paid=Decimal("0"))]
        self.assertIn("NEGATIVE_HOLDING", codes(audit([cyl()], rows, as_of=AS_OF)))

    def test_stale_holding(self):
        r = audit([cyl()], [mv(day=date(2026, 8, 1))], as_of=AS_OF, stale_days=90)
        self.assertIn("STALE_HOLDING", codes(r))

    def test_return_brand_mismatch(self):
        other = cyl(cylinder_id="CYL-2", brand="BrandB")
        rows = [mv(), mv(movement_id="M-2", kind="empty_return", cylinder_id="CYL-2",
                         gas_price=Decimal("0"), deposit_taken=Decimal("0"),
                         paid=Decimal("0"), receipt_no="R-2")]
        self.assertIn("RETURN_BRAND_MISMATCH", codes(audit([cyl(), other], rows, as_of=AS_OF)))


class RenderAndCliTests(unittest.TestCase):
    def test_mask_phone(self):
        self.assertEqual(mask_phone("01710000001"), "017***001")
        self.assertEqual(mask_phone(""), "")

    def test_example_files_audit(self):
        r = audit(load_cylinders(ROOT / "examples/cylinders.csv"),
                  load_movements(ROOT / "examples/movements.csv"), as_of=AS_OF,
                  max_price_per_kg=Decimal("177.92"), deposit_per_cylinder=Decimal("1500"))
        got = codes(r)
        for expected in ["RETEST_OVERDUE", "UNDERWEIGHT", "SEAL_BROKEN", "NO_RETEST_DATE",
                         "MISSING_RECEIPT", "OVERCHARGE", "EMPTY_PENDING", "MONEY_DUE",
                         "DEPOSIT_SHORTFALL", "DEPOSIT_REFUND_DUE", "STALE_HOLDING"]:
            self.assertIn(expected, got, expected)
        self.assertTrue(r.critical)

    def test_renders(self):
        r = audit([cyl()], [mv(paid=Decimal("1"))], as_of=AS_OF)
        self.assertIn("MONEY_DUE", render_text(r))
        self.assertIn("017***001", render_text(r))
        self.assertNotIn("01710000001", render_text(r))
        self.assertIn("severity,code", render_csv(r))
        data = json.loads(render_json(r))
        self.assertEqual(data["customers"][0]["phone_masked"], "017***001")

    def test_cli_strict_exit_code(self):
        import contextlib, io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main(["audit", "--cylinders", str(ROOT / "examples/cylinders.csv"),
                         "--movements", str(ROOT / "examples/movements.csv"),
                         "--as-of", "2026-12-28", "--strict"])
        self.assertEqual(code, 2)
        self.assertIn("RETEST_OVERDUE", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
