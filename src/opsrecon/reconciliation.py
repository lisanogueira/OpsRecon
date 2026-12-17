"""Regra de conciliação: compara o lado interno com o do custodiante."""

from __future__ import annotations

import io
from decimal import Decimal
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from opsrecon.schema import NUMERIC_COLUMNS

ATTRIBUTES = ("trade_date", "account_id", "asset", "side", "currency")
ZERO = Decimal(0)
TOP_BREAKS = 10

_DECIMAL = pa.decimal128(24, 8)
PARQUET_SCHEMA = pa.schema(
    [
        ("operation_id", pa.string()),
        ("status", pa.string()),
        ("break_types", pa.string()),
        ("impact", _DECIMAL),
        ("impact_currency", pa.string()),
        *[(f"{c}_{s}", pa.string()) for c in ATTRIBUTES for s in ("internal", "custodian")],
        *[(f"{c}_{s}", _DECIMAL) for c in NUMERIC_COLUMNS for s in ("internal", "custodian")],
    ]
)


def _side(frame: pd.DataFrame, source: str) -> pd.DataFrame:
    """Uma linha por operação de um dos lados, com contagem e total bruto."""
    rows = frame[frame["source"] == source].drop(columns="source")
    grouped = rows.groupby("operation_id", sort=False)["gross_amount"]
    totals = pd.DataFrame({"count": grouped.size(), "total": grouped.agg(lambda v: sum(v, ZERO))})
    first = rows.drop_duplicates("operation_id").set_index("operation_id")
    return first.join(totals).add_suffix(f"_{source.lower()}")


def _classify(row: Any, amount_tolerance: Decimal, price_tolerance: Decimal) -> list[str]:
    if row._merge == "left_only":
        return ["MISSING_IN_CUSTODIAN"]
    if row._merge == "right_only":
        return ["MISSING_IN_INTERNAL"]
    if row.count_internal > 1 or row.count_custodian > 1:
        # Com repetição não dá para saber qual linha comparar com qual.
        return ["DUPLICATED"]
    breaks = [
        f"{name.upper()}_MISMATCH"
        for name in ATTRIBUTES
        if getattr(row, f"{name}_internal") != getattr(row, f"{name}_custodian")
    ]
    if row.quantity_internal != row.quantity_custodian:
        breaks.append("QUANTITY_MISMATCH")
    if abs(row.unit_price_internal - row.unit_price_custodian) > price_tolerance:
        breaks.append("PRICE_MISMATCH")
    if abs(row.gross_amount_internal - row.gross_amount_custodian) > amount_tolerance:
        breaks.append("AMOUNT_MISMATCH")
    return breaks


def _impact(row: Any, breaks: list[str]) -> tuple[Decimal, str]:
    """Diferença financeira entre os lados, na moeda da operação."""
    if row._merge == "right_only":
        return row.total_custodian, row.currency_custodian
    if row._merge == "left_only" or "CURRENCY_MISMATCH" in breaks:
        # Moedas diferentes não se subtraem: assume o valor interno inteiro.
        return row.total_internal, row.currency_internal
    if not breaks:
        return ZERO, row.currency_internal
    return abs(row.total_internal - row.total_custodian), row.currency_internal


def reconcile(
    records: list[dict[str, str]],
    amount_tolerance: Decimal = Decimal("0.01"),
    price_tolerance: Decimal = ZERO,
) -> pd.DataFrame:
    """Devolve uma linha por operação, com status, divergências e impacto."""
    frame = pd.DataFrame(records).astype(object)
    for column in NUMERIC_COLUMNS:
        frame[column] = frame[column].map(Decimal)

    merged = (
        _side(frame, "INTERNAL")
        .merge(
            _side(frame, "CUSTODIAN"),
            how="outer",
            left_index=True,
            right_index=True,
            indicator=True,
        )
        .rename_axis("operation_id")
        .reset_index()
    )
    # _Row dá acesso por nome, inclusive a "_merge", que itertuples renomearia.
    statuses, types, impacts, currencies = [], [], [], []
    columns = list(merged.columns)
    for values in merged.itertuples(index=False, name=None):
        row = _Row(zip(columns, values, strict=True))
        breaks = _classify(row, amount_tolerance, price_tolerance)
        impact, currency = _impact(row, breaks)
        statuses.append("BREAK" if breaks else "MATCHED")
        types.append("|".join(breaks))
        impacts.append(impact)
        currencies.append(currency)
    merged["status"] = statuses
    merged["break_types"] = types
    merged["impact"] = impacts
    merged["impact_currency"] = currencies
    return merged[PARQUET_SCHEMA.names].sort_values("operation_id", ignore_index=True)


class _Row(dict):
    __getattr__ = dict.__getitem__


def to_parquet(result: pd.DataFrame) -> bytes:
    table = pa.Table.from_pandas(result, schema=PARQUET_SCHEMA, preserve_index=False)
    buffer = io.BytesIO()
    pq.write_table(table, buffer, compression="snappy")
    return buffer.getvalue()


def build_summary(result: pd.DataFrame) -> dict[str, Any]:
    """Agregados usados no relatório, no resumo por IA e nas métricas."""
    breaks = result[result["status"] == "BREAK"]
    by_type = breaks["break_types"].str.split("|").explode().value_counts()
    by_currency = breaks.groupby("impact_currency")["impact"].agg(lambda v: sum(v, ZERO))
    top = breaks.sort_values("impact", ascending=False, kind="stable").head(TOP_BREAKS)
    total, broken = len(result), len(breaks)
    return {
        "total_operations": total,
        "matched": total - broken,
        "breaks": broken,
        "match_rate": round(100 * (total - broken) / total, 2),
        "breaks_by_type": {str(k): int(v) for k, v in by_type.items()},
        "impact_by_currency": {str(k): f"{v:.2f}" for k, v in by_currency.items()},
        "top_breaks": [
            {
                "operation_id": r.operation_id,
                "break_types": r.break_types.split("|"),
                "impact": f"{r.impact:.2f}",
                "currency": r.impact_currency,
            }
            for r in top.itertuples()
        ],
    }
