import io
from decimal import Decimal

import pyarrow.parquet as pq
import pytest

from conftest import make_pair, make_row
from generate_data import generate
from opsrecon.reconciliation import build_summary, reconcile, to_parquet


def single(rows, **options):
    result = reconcile(rows, **options)
    assert len(result) == 1
    return result.iloc[0]


def test_identical_sides_match():
    row = single(make_pair())
    assert (row.status, row.break_types, row.impact) == ("MATCHED", "", 0)


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"quantity": "200"}, "QUANTITY_MISMATCH"),
        ({"unit_price": "10.51"}, "PRICE_MISMATCH"),
        ({"gross_amount": "1060.00"}, "AMOUNT_MISMATCH"),
        ({"asset": "BETA4"}, "ASSET_MISMATCH"),
        ({"side": "SELL"}, "SIDE_MISMATCH"),
        ({"account_id": "ACC0002"}, "ACCOUNT_ID_MISMATCH"),
        ({"trade_date": "2026-12-16"}, "TRADE_DATE_MISMATCH"),
        ({"side": "SELL", "quantity": "1"}, "SIDE_MISMATCH|QUANTITY_MISMATCH"),
    ],
)
def test_field_mismatches(changes, expected):
    row = single(make_pair(**changes))
    assert (row.status, row.break_types) == ("BREAK", expected)


@pytest.mark.parametrize(
    ("amount", "status"), [("1050.01", "MATCHED"), ("1050.02", "BREAK"), ("1049.99", "MATCHED")]
)
def test_amount_tolerance_is_exact(amount, status):
    assert single(make_pair(gross_amount=amount)).status == status


def test_price_tolerance():
    rows = make_pair(unit_price="10.51")
    assert single(rows, price_tolerance=Decimal("0.01")).status == "MATCHED"


def test_equivalent_numbers_match():
    assert single(make_pair(quantity="100.000", unit_price="10.5")).status == "MATCHED"


@pytest.mark.parametrize(
    ("source", "expected"),
    [("INTERNAL", "MISSING_IN_CUSTODIAN"), ("CUSTODIAN", "MISSING_IN_INTERNAL")],
)
def test_missing_side_has_full_impact(source, expected):
    result = reconcile([*make_pair("OP-0"), make_row("OP-1", source)])
    row = result.iloc[1]
    assert (row.break_types, row.impact) == (expected, Decimal("1050.00"))


def test_duplicate_impact_is_the_net_difference():
    row = single([*make_pair(), make_row("OP-1", "CUSTODIAN")])
    assert (row.break_types, row.impact) == ("DUPLICATED", Decimal("1050.00"))


def test_different_currencies_are_never_subtracted():
    row = single(make_pair(currency="USD", gross_amount="1000.00"))
    assert (row.impact, row.impact_currency) == (Decimal("1050.00"), "BRL")


def test_summary_separates_currencies():
    rows = [
        *make_pair("OP-1", gross_amount="1060.00"),
        make_row("OP-2", currency="USD"),
        *make_pair("OP-3"),
    ]
    summary = build_summary(reconcile(rows))
    assert summary["impact_by_currency"] == {"BRL": "10.00", "USD": "1050.00"}
    assert (summary["total_operations"], summary["breaks"]) == (3, 2)
    assert summary["match_rate"] == 33.33
    assert summary["top_breaks"][0]["operation_id"] == "OP-2"


def test_parquet_keeps_decimals():
    rows = [*make_pair("OP-1", unit_price="10.12345678"), make_row("OP-2")]
    table = pq.read_table(io.BytesIO(to_parquet(reconcile(rows)))).to_pylist()
    assert table[0]["unit_price_custodian"] == Decimal("10.12345678")
    assert table[1]["unit_price_custodian"] is None


def test_finds_exactly_the_planted_breaks():
    rows, planted = generate(operations=2000, break_rate=0.1, day="2026-12-17", seed=7)
    found = build_summary(reconcile(rows))
    by_type = found["breaks_by_type"]
    assert found["total_operations"] == 2000
    assert found["breaks"] == planted.total() == 200
    assert by_type["MISSING_IN_CUSTODIAN"] == planted["missing_custodian"]
    assert by_type["MISSING_IN_INTERNAL"] == planted["missing_internal"]
    assert by_type["DUPLICATED"] == planted["duplicated"]
    assert by_type["QUANTITY_MISMATCH"] == planted["quantity"]
    assert by_type["PRICE_MISMATCH"] == planted["price"]
