"""Deterministic SYNTHETIC demo data with known, injected defects.

Generates customers / products / orders CSVs for a fictional retailer and a
`ground_truth.json` listing exactly which source rows received which defect.
Tests use the ground truth to measure that the engine finds every injected
defect and nothing else (precision and recall on known errors).

No real people: names are random combinations, emails use the reserved
example.com/example.org domains and phone numbers use the Ofcom drama range
(07700 900xxx).
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

FIRST = [
    "Aisha",
    "Ben",
    "Chloe",
    "Daniel",
    "Emma",
    "Farhan",
    "Grace",
    "Harry",
    "Isla",
    "Jack",
    "Kiran",
    "Lily",
    "Mohammed",
    "Nia",
    "Oliver",
    "Priya",
    "Quinn",
    "Ruby",
    "Sam",
    "Tom",
    "Uma",
    "Victor",
    "Wei",
    "Yusuf",
    "Zara",
]
LAST = [
    "Ahmed",
    "Brown",
    "Clarke",
    "Davies",
    "Evans",
    "Fraser",
    "Green",
    "Hughes",
    "Iqbal",
    "Jones",
    "Khan",
    "Lewis",
    "Murphy",
    "Nguyen",
    "Owen",
    "Patel",
    "Roberts",
    "Singh",
    "Taylor",
    "Walker",
    "Wilson",
    "Wright",
    "Young",
]
SEGMENTS = ["Consumer", "Small Business", "Enterprise"]
CATEGORIES = ["Laptops", "Monitors", "Accessories", "Networking", "Software"]
ORDER_STATUS = ["Placed", "Shipped", "Delivered", "Cancelled"]
REASONS = ["Customer request", "Out of stock", "Payment failed"]
AREAS = ["GU", "SW", "M", "B", "LS", "EH", "CF", "BS", "NE", "OX"]


def _postcode(rng: np.random.Generator) -> str:
    letters = "ABDEFGHJLNPQRSTUWXYZ"
    return f"{rng.choice(AREAS)}{rng.integers(1, 20)} {rng.integers(1, 10)}{rng.choice(list(letters))}{rng.choice(list(letters))}"


class _Injector:
    """Hands out disjoint row positions so injected defects never overlap by accident."""

    def __init__(self, n: int, rng: np.random.Generator) -> None:
        self.free = list(rng.permutation(n))
        self.truth: dict[str, list[int]] = defaultdict(list)

    def take(self, k: int) -> list[int]:
        picked, self.free = self.free[:k], self.free[k:]
        return [int(i) for i in picked]

    def record(self, rule_id: str, positions: list[int], offset: int = 2) -> None:
        self.truth[rule_id].extend(int(p) + offset for p in positions)


def generate(out_dir: Path, n_customers: int = 5000, n_orders: int = 20000, seed: int = 42) -> dict:
    rng = np.random.default_rng(seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    today = date(2026, 6, 30)  # fixed so output is reproducible

    # ---------------- products (clean reference data)
    products = pd.DataFrame(
        {
            "product_id": [f"P{i:04d}" for i in range(1, 121)],
            "product_name": [f"{c} item {i}" for i, c in zip(range(1, 121), rng.choice(CATEGORIES, 120), strict=True)],
            "category": rng.choice(CATEGORIES, 120),
            "unit_price": np.round(rng.uniform(5, 1500, 120), 2).astype(str),
            "active": rng.choice(["true", "false"], 120, p=[0.9, 0.1]),
        }
    )

    # ---------------- customers
    n = n_customers
    first, last = rng.choice(FIRST, n), rng.choice(LAST, n)
    signup = [today - timedelta(days=int(d)) for d in rng.integers(30, 2000, n)]
    dob = [s - timedelta(days=int(d)) for s, d in zip(signup, rng.integers(18 * 365, 80 * 365, n), strict=True)]
    cust = pd.DataFrame(
        {
            "customer_id": [f"C{i:06d}" for i in range(1, n + 1)],
            "first_name": first,
            "last_name": last,
            "email": [
                f"{f.lower()}.{lname.lower()}{i}@example.{'com' if i % 3 else 'org'}" for i, (f, lname) in enumerate(zip(first, last, strict=True))
            ],
            "phone": [f"+44 7700 900{rng.integers(0, 1000):03d}" for _ in range(n)],
            "postcode": [_postcode(rng) for _ in range(n)],
            "segment": rng.choice(SEGMENTS, n, p=[0.7, 0.2, 0.1]),
            "signup_date": [d.isoformat() for d in signup],
            "date_of_birth": [d.isoformat() for d in dob],
            "marketing_opt_in": rng.choice(["true", "false"], n),
        }
    )
    inj = _Injector(n, rng)
    rows = inj.take(60)
    cust.loc[rows, "email"] = ""
    inj.record("email.required", rows)
    rows = inj.take(45)
    cust.loc[rows, "email"] = [rng.choice(["{}.at.example.com", "{}@", "{}@example", "{} @example.com"]).format(f"user{i}") for i in rows]
    inj.record("email.format", rows)
    rows = inj.take(30)
    cust.loc[rows, "postcode"] = [rng.choice(["12345", "GU2", "ZZ99 9ZZZ", "N/A-POST"]) for _ in rows]
    inj.record("postcode.format", rows)
    rows = inj.take(10)
    cust.loc[rows, "signup_date"] = [(today + timedelta(days=int(d))).isoformat() for d in rng.integers(400, 900, 10)]
    inj.record("signup_date.date_range", rows)
    rows = inj.take(15)
    cust.loc[rows, "signup_date"] = [pd.Timestamp(v).strftime("%d/%m/%Y") for v in cust.loc[rows, "signup_date"]]
    inj.record("signup_date.type", rows)
    rows = inj.take(10)
    cust.loc[rows, "segment"] = [rng.choice([" consumer", "ENTERPRISE", "small business"]) for _ in rows]
    inj.record("segment.allowed_values", rows)
    rows = inj.take(10)
    cust.loc[rows, "segment"] = "VIP"
    inj.record("segment.allowed_values", rows)
    rows = inj.take(12)  # duplicate business key: copy another customer's id
    donors = inj.take(12)
    cust.loc[rows, "customer_id"] = cust.loc[donors, "customer_id"].to_numpy()
    inj.record("customer_id.unique", [max(r, d) for r, d in zip(rows, donors, strict=True)])
    rows = inj.take(10)  # date of birth after signup (business rule)
    cust.loc[rows, "date_of_birth"] = [(pd.Timestamp(s) + pd.Timedelta(days=30)).date().isoformat() for s in cust.loc[rows, "signup_date"]]
    inj.record("dob_before_signup", rows)
    # exact duplicate rows appended at the end
    dup_src = inj.take(8)
    dups = cust.loc[dup_src].copy()
    start = len(cust)
    cust = pd.concat([cust, dups], ignore_index=True)
    dup_positions = list(range(start, start + len(dups)))
    inj.record("dataset.duplicate_rows", dup_positions)
    inj.record("customer_id.unique", dup_positions)
    cust_truth = dict(inj.truth)

    # ---------------- orders
    m = n_orders
    valid_customers = cust["customer_id"].iloc[:n].unique()
    order_date = [today - timedelta(days=int(d)) for d in rng.integers(1, 700, m)]
    status = rng.choice(ORDER_STATUS, m, p=[0.15, 0.25, 0.5, 0.1])
    ship = [
        (o + timedelta(days=int(d))).isoformat() if s in ("Shipped", "Delivered") else ""
        for o, d, s in zip(order_date, rng.integers(0, 6, m), status, strict=True)
    ]
    orders = pd.DataFrame(
        {
            "order_id": [f"O{i:07d}" for i in range(1, m + 1)],
            "customer_id": rng.choice(valid_customers, m),
            "product_id": rng.choice(products["product_id"], m),
            "order_date": [d.isoformat() for d in order_date],
            "ship_date": ship,
            "quantity": rng.integers(1, 6, m).astype(str),
            "discount_pct": rng.choice(["0", "5", "10", "15"], m),
            "status": status,
            "cancellation_reason": [rng.choice(REASONS) if s == "Cancelled" else "" for s in status],
        }
    )
    inj = _Injector(m, rng)
    rows = inj.take(25)
    orders.loc[rows, "customer_id"] = [f"C9{i:05d}" for i in range(25)]
    inj.record("customer_fk", rows)
    rows = inj.take(15)
    orders.loc[rows, "product_id"] = [f"P9{i:03d}" for i in range(15)]
    inj.record("product_fk", rows)
    shipped = [i for i in inj.free if orders.at[i, "status"] in ("Shipped", "Delivered")][:30]
    inj.free = [i for i in inj.free if i not in set(shipped)]
    orders.loc[shipped, "ship_date"] = [(pd.Timestamp(o) - pd.Timedelta(days=3)).date().isoformat() for o in orders.loc[shipped, "order_date"]]
    inj.record("ship_after_order", shipped)
    rows = inj.take(20)
    orders.loc[rows, "quantity"] = [str(-int(v)) for v in rng.integers(1, 5, 20)]
    inj.record("quantity.range", rows)
    rows = inj.take(10)
    orders.loc[rows, "quantity"] = "two"
    inj.record("quantity.type", rows)
    cancelled = [i for i in inj.free if orders.at[i, "status"] == "Cancelled"][:18]
    inj.free = [i for i in inj.free if i not in set(cancelled)]
    orders.loc[cancelled, "cancellation_reason"] = ""
    inj.record("cancel_reason.cancellation_reason", cancelled)
    rows = inj.take(10)
    donors = inj.take(10)
    orders.loc[rows, "order_id"] = orders.loc[donors, "order_id"].to_numpy()
    inj.record("order_id.unique", [max(r, d) for r, d in zip(rows, donors, strict=True)])
    rows = inj.take(5)
    orders.loc[rows, "discount_pct"] = "120"
    inj.record("discount_pct.range", rows)
    placed = [i for i in inj.free if orders.at[i, "status"] == "Shipped"][:25]
    orders.loc[placed, "status"] = "shipped"
    inj.record("status.allowed_values", placed)
    order_truth = dict(inj.truth)

    cust.to_csv(out_dir / "customers.csv", index=False)
    orders.to_csv(out_dir / "orders.csv", index=False)
    products.to_csv(out_dir / "products.csv", index=False)
    truth = {
        "customers": cust_truth,
        "orders": order_truth,
        "products": {},
        "seed": seed,
        "note": "Synthetic data. Row numbers are spreadsheet rows (header = row 1).",
    }
    (out_dir / "ground_truth.json").write_text(json.dumps(truth, indent=2), encoding="utf-8")
    return truth


def make_large_customers(path: Path, n_rows: int, seed: int = 7) -> Path:
    """Large synthetic customer file for performance testing (about 1% defects)."""
    rng = np.random.default_rng(seed)
    ids = np.char.add("C", np.char.zfill(np.arange(1, n_rows + 1).astype(str), 8))
    emails = np.char.add(np.char.add("user", np.arange(n_rows).astype(str)), "@example.com")
    bad = rng.random(n_rows) < 0.01
    emails = np.where(bad, "broken-email", emails)
    df = pd.DataFrame(
        {
            "customer_id": ids,
            "first_name": rng.choice(FIRST, n_rows),
            "last_name": rng.choice(LAST, n_rows),
            "email": emails,
            "phone": "+44 7700 900123",
            "postcode": "GU2 7XH",
            "segment": rng.choice([*SEGMENTS, "VIP"], n_rows, p=[0.69, 0.2, 0.1, 0.01]),
            "signup_date": "2024-01-15",
            "date_of_birth": "1990-05-01",
            "marketing_opt_in": rng.choice(["true", "false"], n_rows),
        }
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)
    return path
