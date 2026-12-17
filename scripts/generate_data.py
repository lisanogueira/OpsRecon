#!/usr/bin/env python3
"""Gera um arquivo diário fictício, com divergências conhecidas.

Exemplos:
    python scripts/generate_data.py
    python scripts/generate_data.py --operations 5000 --break-rate 0.08 --format json
    python scripts/generate_data.py --invalid   # arquivo que deve ir para a quarentena
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path

COLUMNS = [
    "operation_id",
    "source",
    "trade_date",
    "account_id",
    "asset",
    "side",
    "quantity",
    "unit_price",
    "gross_amount",
    "currency",
]
# Ativos inventados: nenhum dado real é usado.
ASSETS = {
    "ALFA3": ("BRL", 2800),
    "BETA4": ("BRL", 1250),
    "GAMA11": ("BRL", 9900),
    "DELTA3": ("BRL", 6340),
    "OMEGA.US": ("USD", 18500),
    "SIGMA.US": ("USD", 4200),
}
CENT = Decimal("0.01")
BREAK_KINDS = ("missing_custodian", "missing_internal", "quantity", "price", "duplicated")


def _operation(rng: random.Random, number: int, day: str) -> dict[str, str]:
    asset = rng.choice(list(ASSETS))
    currency, base_cents = ASSETS[asset]
    price = Decimal(round(base_cents * rng.uniform(0.95, 1.05))) / 100
    quantity = rng.randrange(100, 10_001, 100)
    return {
        "operation_id": f"OP-{day.replace('-', '')}-{number:06d}",
        "trade_date": day,
        "account_id": f"ACC{rng.randrange(1, 200):04d}",
        "asset": asset,
        "side": rng.choice(["BUY", "SELL"]),
        "quantity": str(quantity),
        "unit_price": f"{price:.2f}",
        "gross_amount": f"{price * quantity:.2f}",
        "currency": currency,
    }


def _reprice(row: dict[str, str]) -> None:
    amount = Decimal(row["quantity"]) * Decimal(row["unit_price"])
    row["gross_amount"] = f"{amount:.2f}"


def generate(
    operations: int, break_rate: float, day: str, seed: int
) -> tuple[list[dict[str, str]], Counter]:
    """Devolve os registros e quantas divergências de cada tipo foram plantadas."""
    rng = random.Random(seed)
    planted: Counter = Counter()
    rows: list[dict[str, str]] = []
    broken = set(rng.sample(range(operations), round(operations * break_rate)))
    for number in range(operations):
        internal = _operation(rng, number + 1, day)
        custodian = dict(internal)
        pair = [("INTERNAL", internal), ("CUSTODIAN", custodian)]
        if number in broken:
            kind = rng.choice(BREAK_KINDS)
            planted[kind] += 1
            if kind == "missing_custodian":
                pair.pop()
            elif kind == "missing_internal":
                pair.pop(0)
            elif kind == "quantity":
                custodian["quantity"] = str(int(custodian["quantity"]) + 100)
                _reprice(custodian)
            elif kind == "price":
                custodian["unit_price"] = str(Decimal(custodian["unit_price"]) + CENT)
                _reprice(custodian)
            else:
                pair.append(("CUSTODIAN", custodian))
        rows += [{"source": source, **row} for source, row in pair]
    rng.shuffle(rows)
    return [{c: row[c] for c in COLUMNS} for row in rows], planted


def write(rows: list[dict[str, str]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".json":
        path.write_text(json.dumps(rows, indent=1), encoding="utf-8")
        return
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--operations", type=int, default=1000)
    parser.add_argument("--break-rate", type=float, default=0.05, help="entre 0 e 1")
    parser.add_argument("--date", type=date.fromisoformat, default=date.today())
    parser.add_argument("--format", choices=["csv", "json"], default="csv")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--invalid", action="store_true", help="remove uma coluna obrigatória")
    parser.add_argument("--output-dir", type=Path, default=Path("data"))
    args = parser.parse_args()
    if args.operations < 1 or not 0 <= args.break_rate <= 1:
        parser.error("use --operations >= 1 e --break-rate entre 0 e 1")

    day = args.date.isoformat()
    rows, planted = generate(args.operations, args.break_rate, day, args.seed)
    if args.invalid:
        for row in rows:
            del row["currency"]
    name = f"operacoes{'_invalido' if args.invalid else ''}.{args.format}"
    path = args.output_dir / "incoming" / day / name
    write(rows, path)
    print(f"{path}: {len(rows)} registros, {planted.total()} divergências {dict(planted)}")


if __name__ == "__main__":
    main()
