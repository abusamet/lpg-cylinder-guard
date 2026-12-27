# SPDX-License-Identifier: MIT
# Author: Abu Samet Ibna Haque
"""Offline LPG cylinder safety, deposit and empty-return audit.

The audit reads two CSV sheets a retailer already keeps (cylinders and
movements) and answers three questions a sales book cannot: which cylinders
are unsafe or due for re-testing, who is holding empties, and whose deposit
or money balance does not match the cylinders they hold. It never invents a
regulated price: the optional maximum price per kg is supplied by the user.
"""
from __future__ import annotations

import csv
import io
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Dict, Iterable, List, Optional

OUT_TYPES = {"package", "refill"}
IN_TYPES = {"empty_return"}
KNOWN_TYPES = OUT_TYPES | IN_TYPES | {"deposit_refund"}
DAMAGED_WORDS = ("dent", "rust", "damaged", "leak", "crack", "bulge", "corrod")
TRUE_WORDS = {"yes", "y", "true", "1", "ok", "sealed"}
FALSE_WORDS = {"no", "n", "false", "0", "broken", "missing"}


def money(value) -> Decimal:
    try:
        return Decimal(str(value).strip().replace(",", "") or "0")
    except (InvalidOperation, AttributeError):
        return Decimal("0")


def num(value) -> Optional[float]:
    try:
        text = str(value).strip()
        return float(text) if text else None
    except (TypeError, ValueError):
        return None


def parse_date(value) -> Optional[date]:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def parse_bool(value) -> Optional[bool]:
    text = str(value or "").strip().lower()
    if text in TRUE_WORDS:
        return True
    if text in FALSE_WORDS:
        return False
    return None


def mask_phone(phone: str) -> str:
    digits = "".join(c for c in str(phone or "") if c.isdigit())
    if len(digits) < 7:
        return "***" if digits else ""
    return digits[:3] + "***" + digits[-3:]


@dataclass
class Cylinder:
    cylinder_id: str
    brand: str = ""
    size_kg: Optional[float] = None
    status: str = ""
    manufacture_date: Optional[date] = None
    retest_due_date: Optional[date] = None
    empty_weight_kg: Optional[float] = None
    gross_weight_kg: Optional[float] = None
    seal_ok: Optional[bool] = None
    condition: str = ""

    @property
    def damaged(self) -> bool:
        text = (self.condition + " " + self.status).lower()
        return any(word in text for word in DAMAGED_WORDS)

    @property
    def quarantined(self) -> bool:
        return self.status.strip().lower() in {"quarantine", "quarantined", "destroyed", "retired"}


@dataclass
class Movement:
    movement_id: str
    day: Optional[date]
    customer_id: str
    customer_name: str = ""
    phone: str = ""
    cylinder_id: str = ""
    kind: str = ""
    gas_price: Decimal = Decimal("0")
    deposit_taken: Decimal = Decimal("0")
    deposit_refunded: Decimal = Decimal("0")
    delivery_charge: Decimal = Decimal("0")
    paid: Decimal = Decimal("0")
    receipt_no: str = ""

    @property
    def charge(self) -> Decimal:
        return self.gas_price + self.delivery_charge + self.deposit_taken - self.deposit_refunded

    @property
    def due(self) -> Decimal:
        return self.charge - self.paid


@dataclass
class Flag:
    severity: str  # critical | warning | info
    code: str
    subject: str
    detail: str
    taka: Decimal = Decimal("0")

    def as_dict(self) -> dict:
        return {"severity": self.severity, "code": self.code, "subject": self.subject,
                "detail": self.detail, "taka": float(self.taka)}


@dataclass
class CustomerState:
    customer_id: str
    name: str = ""
    phone: str = ""
    cylinders_out: int = 0
    empties_returned: int = 0
    deposit_held: Decimal = Decimal("0")
    money_due: Decimal = Decimal("0")
    last_day: Optional[date] = None
    brands_out: set = field(default_factory=set)

    @property
    def holding(self) -> int:
        return self.cylinders_out - self.empties_returned


def load_cylinders(path) -> List[Cylinder]:
    rows = []
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            cid = (row.get("cylinder_id") or "").strip()
            if not cid:
                continue
            rows.append(Cylinder(
                cylinder_id=cid,
                brand=(row.get("brand") or "").strip(),
                size_kg=num(row.get("size_kg")),
                status=(row.get("status") or "").strip(),
                manufacture_date=parse_date(row.get("manufacture_date")),
                retest_due_date=parse_date(row.get("retest_due_date")),
                empty_weight_kg=num(row.get("empty_weight_kg")),
                gross_weight_kg=num(row.get("gross_weight_kg")),
                seal_ok=parse_bool(row.get("seal_ok")),
                condition=(row.get("condition") or "").strip(),
            ))
    return rows


def load_movements(path) -> List[Movement]:
    rows = []
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            mid = (row.get("movement_id") or "").strip()
            if not mid:
                continue
            rows.append(Movement(
                movement_id=mid,
                day=parse_date(row.get("date")),
                customer_id=(row.get("customer_id") or "").strip(),
                customer_name=(row.get("customer_name") or "").strip(),
                phone=(row.get("phone") or "").strip(),
                cylinder_id=(row.get("cylinder_id") or "").strip(),
                kind=(row.get("type") or "").strip().lower(),
                gas_price=money(row.get("gas_price")),
                deposit_taken=money(row.get("deposit_taken")),
                deposit_refunded=money(row.get("deposit_refunded")),
                delivery_charge=money(row.get("delivery_charge")),
                paid=money(row.get("paid")),
                receipt_no=(row.get("receipt_no") or "").strip(),
            ))
    return rows


@dataclass
class AuditResult:
    as_of: date
    flags: List[Flag]
    customers: List[CustomerState]
    stock: Dict[str, int]
    totals: Dict[str, Decimal]

    @property
    def critical(self) -> List[Flag]:
        return [f for f in self.flags if f.severity == "critical"]

    def as_dict(self) -> dict:
        return {
            "as_of": self.as_of.isoformat(),
            "stock": self.stock,
            "totals": {k: float(v) for k, v in self.totals.items()},
            "flags": [f.as_dict() for f in self.flags],
            "customers": [{
                "customer_id": c.customer_id, "name": c.name,
                "phone_masked": mask_phone(c.phone), "holding": c.holding,
                "deposit_held": float(c.deposit_held),
                "money_due": float(c.money_due),
                "last_movement": c.last_day.isoformat() if c.last_day else None,
            } for c in self.customers],
        }


def audit(cylinders: Iterable[Cylinder], movements: Iterable[Movement],
          as_of: Optional[date] = None, max_price_per_kg: Optional[Decimal] = None,
          deposit_per_cylinder: Decimal = Decimal("0"),
          weight_tolerance_kg: float = 0.3, stale_days: int = 90,
          retest_warn_days: int = 90) -> AuditResult:
    as_of = as_of or date.today()
    cylinders = list(cylinders)
    movements = list(movements)
    flags: List[Flag] = []
    by_id: Dict[str, Cylinder] = {}
    for cyl in cylinders:
        if cyl.cylinder_id in by_id:
            flags.append(Flag("critical", "DUPLICATE_CYLINDER", cyl.cylinder_id,
                              "same cylinder_id appears twice in the cylinder sheet"))
        by_id.setdefault(cyl.cylinder_id, cyl)

    # --- cylinder safety -------------------------------------------------
    for cyl in cylinders:
        if cyl.quarantined:
            continue
        if cyl.retest_due_date is None:
            flags.append(Flag("warning", "NO_RETEST_DATE", cyl.cylinder_id,
                              "no re-test due date recorded; traceability record incomplete"))
        elif cyl.retest_due_date < as_of:
            flags.append(Flag("critical", "RETEST_OVERDUE", cyl.cylinder_id,
                              "re-test was due %s (%d days ago); quarantine until tested"
                              % (cyl.retest_due_date, (as_of - cyl.retest_due_date).days)))
        elif (cyl.retest_due_date - as_of).days <= retest_warn_days:
            flags.append(Flag("warning", "RETEST_DUE_SOON", cyl.cylinder_id,
                              "re-test due %s (in %d days)"
                              % (cyl.retest_due_date, (cyl.retest_due_date - as_of).days)))
        if cyl.damaged:
            flags.append(Flag("critical", "DAMAGED_NOT_QUARANTINED", cyl.cylinder_id,
                              "condition/status says '%s' but status is not quarantine"
                              % (cyl.condition or cyl.status)))
        status = cyl.status.strip().lower()
        if status == "full" and cyl.seal_ok is False:
            flags.append(Flag("critical", "SEAL_BROKEN", cyl.cylinder_id,
                              "full cylinder with broken/missing seal; do not sell"))
        if status == "full" and None not in (cyl.size_kg, cyl.empty_weight_kg, cyl.gross_weight_kg):
            expected = cyl.empty_weight_kg + cyl.size_kg
            short = expected - cyl.gross_weight_kg
            if short > weight_tolerance_kg:
                flags.append(Flag("warning", "UNDERWEIGHT", cyl.cylinder_id,
                                  "gross %.2f kg vs expected %.2f kg (empty %.2f + %.2f kg gas); short %.2f kg"
                                  % (cyl.gross_weight_kg, expected, cyl.empty_weight_kg,
                                     cyl.size_kg, short)))

    # --- movements --------------------------------------------------------
    customers: Dict[str, CustomerState] = {}
    seen_movements, seen_receipts = Counter(), Counter()
    returns_by_day = Counter()
    for mv in movements:
        if mv.kind in IN_TYPES and mv.day:
            returns_by_day[(mv.customer_id, mv.day)] += 1
    totals = defaultdict(Decimal)

    for mv in movements:
        seen_movements[mv.movement_id] += 1
        if mv.receipt_no and mv.kind in OUT_TYPES:
            seen_receipts[mv.receipt_no] += 1
        cust = customers.setdefault(mv.customer_id, CustomerState(mv.customer_id))
        cust.name = cust.name or mv.customer_name
        cust.phone = cust.phone or mv.phone
        if mv.day and (cust.last_day is None or mv.day > cust.last_day):
            cust.last_day = mv.day
        cust.deposit_held += mv.deposit_taken - mv.deposit_refunded
        cust.money_due += mv.due
        totals["gas_sales"] += mv.gas_price
        totals["delivery_charges"] += mv.delivery_charge
        totals["collected"] += mv.paid

        if mv.kind not in KNOWN_TYPES:
            flags.append(Flag("warning", "UNKNOWN_MOVEMENT_TYPE", mv.movement_id,
                              "type '%s' is not package/refill/empty_return/deposit_refund" % mv.kind))
            continue
        cyl = by_id.get(mv.cylinder_id) if mv.cylinder_id else None
        if mv.kind in OUT_TYPES | IN_TYPES and mv.cylinder_id and cyl is None:
            flags.append(Flag("warning", "UNKNOWN_CYLINDER", mv.movement_id,
                              "cylinder %s is not in the cylinder sheet" % mv.cylinder_id))
        if mv.kind in OUT_TYPES:
            cust.cylinders_out += 1
            if cyl and cyl.brand:
                cust.brands_out.add(cyl.brand.lower())
            if not mv.receipt_no:
                flags.append(Flag("warning", "MISSING_RECEIPT", mv.movement_id,
                                  "sale to %s has no receipt number" % (mv.customer_name or mv.customer_id)))
            if cyl and not cyl.quarantined and (
                    cyl.damaged or (cyl.retest_due_date and cyl.retest_due_date < as_of)):
                flags.append(Flag("critical", "UNSAFE_CYLINDER_SOLD", mv.movement_id,
                                  "cylinder %s went out while damaged or past its re-test date"
                                  % cyl.cylinder_id))
            if max_price_per_kg and cyl and cyl.size_kg and mv.gas_price > 0:
                cap = (max_price_per_kg * Decimal(str(cyl.size_kg))).quantize(Decimal("0.01"))
                if mv.gas_price > cap:
                    flags.append(Flag("warning", "OVERCHARGE", mv.movement_id,
                                      "gas price Tk %s above your cap Tk %s for %.2f kg"
                                      % (mv.gas_price, cap, cyl.size_kg),
                                      mv.gas_price - cap))
            if mv.kind == "refill" and mv.day and returns_by_day[(mv.customer_id, mv.day)] == 0:
                flags.append(Flag("info", "EMPTY_PENDING", mv.movement_id,
                                  "refill with no empty_return recorded the same day for %s"
                                  % (mv.customer_name or mv.customer_id)))
        if mv.kind in IN_TYPES:
            cust.empties_returned += 1
            if cyl and cyl.brand and cust.brands_out and cyl.brand.lower() not in cust.brands_out:
                flags.append(Flag("info", "RETURN_BRAND_MISMATCH", mv.movement_id,
                                  "returned %s cylinder but %s only took %s"
                                  % (cyl.brand, mv.customer_name or mv.customer_id,
                                     ", ".join(sorted(cust.brands_out)))))

    for mid, count in seen_movements.items():
        if count > 1:
            flags.append(Flag("critical", "DUPLICATE_MOVEMENT", mid,
                              "movement_id recorded %d times; balances may double-count" % count))
    for receipt, count in seen_receipts.items():
        if count > 1:
            flags.append(Flag("warning", "DUPLICATE_RECEIPT", receipt,
                              "receipt number used %d times" % count))

    # --- customer balances -------------------------------------------------
    for cust in customers.values():
        label = cust.name or cust.customer_id
        if cust.holding < 0:
            flags.append(Flag("critical", "NEGATIVE_HOLDING", label,
                              "returned %d more empties than cylinders taken; a sale row is missing"
                              % (-cust.holding)))
        if deposit_per_cylinder > 0 and cust.holding > 0:
            expected = deposit_per_cylinder * cust.holding
            if cust.deposit_held < expected:
                flags.append(Flag("warning", "DEPOSIT_SHORTFALL", label,
                                  "holds %d cylinder(s), deposit held Tk %s, expected Tk %s"
                                  % (cust.holding, cust.deposit_held, expected),
                                  expected - cust.deposit_held))
        if cust.holding == 0 and cust.deposit_held > 0:
            flags.append(Flag("warning", "DEPOSIT_REFUND_DUE", label,
                              "no cylinders held but Tk %s deposit still held" % cust.deposit_held,
                              cust.deposit_held))
        if cust.deposit_held < 0:
            flags.append(Flag("critical", "DEPOSIT_OVER_REFUNDED", label,
                              "refunded Tk %s more deposit than was taken" % (-cust.deposit_held),
                              -cust.deposit_held))
        if cust.money_due > 0:
            flags.append(Flag("warning", "MONEY_DUE", label,
                              "Tk %s still due (gas + delivery + deposit - paid)" % cust.money_due,
                              cust.money_due))
        elif cust.money_due < 0:
            flags.append(Flag("info", "OVERPAID", label,
                              "Tk %s overpaid; credit it on the next refill" % (-cust.money_due),
                              -cust.money_due))
        if cust.holding > 0 and cust.last_day and (as_of - cust.last_day).days > stale_days:
            flags.append(Flag("info", "STALE_HOLDING", label,
                              "holding %d cylinder(s), no movement for %d days"
                              % (cust.holding, (as_of - cust.last_day).days)))

    stock = dict(Counter((c.status.strip().lower() or "unknown") for c in cylinders))
    totals["money_due"] = sum((c.money_due for c in customers.values() if c.money_due > 0), Decimal("0"))
    totals["deposit_held"] = sum((c.deposit_held for c in customers.values()), Decimal("0"))
    totals["cylinders_with_customers"] = Decimal(sum(max(c.holding, 0) for c in customers.values()))
    order = {"critical": 0, "warning": 1, "info": 2}
    flags.sort(key=lambda f: (order[f.severity], f.code, f.subject))
    return AuditResult(as_of, flags, sorted(customers.values(), key=lambda c: c.customer_id),
                       stock, dict(totals))


def render_text(result: AuditResult) -> str:
    lines = ["LPG cylinder guard audit - as of %s" % result.as_of,
             "Stock: " + (", ".join("%s=%d" % kv for kv in sorted(result.stock.items())) or "none"),
             "Cylinders with customers: %s | Deposit held: Tk %s | Money due: Tk %s"
             % (result.totals.get("cylinders_with_customers", 0),
                result.totals.get("deposit_held", 0), result.totals.get("money_due", 0)),
             ""]
    if not result.flags:
        lines.append("No flags. Cylinders, deposits and balances reconcile.")
    for flag in result.flags:
        lines.append("[%s] %s %s - %s" % (flag.severity.upper(), flag.code, flag.subject, flag.detail))
    drafts = []
    for cust in result.customers:
        if cust.money_due > 0 or cust.holding > 0:
            drafts.append(
                "%s (%s): EN: Assalamu alaikum, our record shows %d cylinder(s) with you and "
                "Tk %s due. Please confirm or return the empty. | BN: আসসালামু আলাইকুম, আমাদের "
                "রেকর্ডে আপনার কাছে %dটি সিলিন্ডার ও %s টাকা বাকি আছে। অনুগ্রহ করে নিশ্চিত করুন "
                "অথবা খালি সিলিন্ডারটি ফেরত দিন।"
                % (cust.name or cust.customer_id, mask_phone(cust.phone), max(cust.holding, 0),
                   cust.money_due, max(cust.holding, 0), cust.money_due))
    if drafts:
        lines += ["", "Customer message drafts (review before sending):"] + drafts
    return "\n".join(lines) + "\n"


def render_csv(result: AuditResult) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["severity", "code", "subject", "detail", "taka"])
    for flag in result.flags:
        writer.writerow([flag.severity, flag.code, flag.subject, flag.detail, flag.taka])
    return buf.getvalue()


def render_json(result: AuditResult) -> str:
    return json.dumps(result.as_dict(), ensure_ascii=False, indent=2) + "\n"
