import json

import pytest

from conftest import make_pair
from opsrecon.schema import COLUMNS, SchemaError, parse_file, validate_records


def to_csv(rows):
    lines = [",".join(rows[0])] + [",".join(r.values()) for r in rows]
    return "\n".join(lines).encode()


def errors_of(body, extension="csv"):
    with pytest.raises(SchemaError) as caught:
        validate_records(parse_file(body, extension))
    return caught.value.errors


def test_csv_and_json_produce_the_same_records():
    rows = make_pair()
    assert parse_file(to_csv(rows), "csv") == parse_file(json.dumps(rows).encode(), "json")
    validate_records(rows)


def test_json_numbers_keep_every_decimal_place():
    body = json.dumps(make_pair()).replace('"10.50"', "10.12345678").encode()
    assert parse_file(body, "json")[0]["unit_price"] == "10.12345678"


def test_accepts_bom_and_extra_columns():
    rows = [{**r, "note": "x"} for r in make_pair()]
    parsed = parse_file(b"\xef\xbb\xbf" + to_csv(rows), "csv")
    assert tuple(parsed[0]) == COLUMNS


@pytest.mark.parametrize(
    ("body", "extension", "expected"),
    [
        (b"", "csv", "colunas ausentes"),
        (",".join(COLUMNS).encode(), "csv", "sem registros"),
        (b"operation_id,source\n1,INTERNAL", "csv", "colunas ausentes"),
        (b"source,source\na,b", "csv", "repetidas"),
        (to_csv(make_pair()) + b"\nOP-2,INTERNAL", "csv", "número de campos"),
        (to_csv(make_pair()) + b",sobra", "csv", "número de campos"),
        ("ação".encode("latin-1"), "csv", "UTF-8"),
        (b"{", "json", "malformado"),
        (b"[NaN]", "json", "malformado"),
        (b'{"a": 1}', "json", "lista de objetos"),
        (b"x", "xlsx", "extensão"),
    ],
)
def test_rejects_broken_files(body, extension, expected):
    assert expected in errors_of(body, extension)[0]


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("operation_id", ""),
        ("source", "OTHER"),
        ("trade_date", "2026-02-30"),
        ("trade_date", "17/12/2026"),
        ("asset", "<script>"),
        ("side", "buy"),
        ("quantity", "-1"),
        ("quantity", "0.00"),
        ("unit_price", "1e5"),
        ("gross_amount", "1.234,56"),
        ("currency", "REAL"),
    ],
)
def test_rejects_invalid_values(column, value):
    rows = make_pair()
    rows[1][column] = value
    body = json.dumps(rows).encode()
    assert any(column in e for e in errors_of(body, "json"))


def test_requires_both_sides():
    assert errors_of(to_csv(make_pair()[:1])) == ["nenhum registro com source=CUSTODIAN"]


def test_error_list_is_capped():
    rows = make_pair(side="?") * 300
    assert len(errors_of(to_csv(rows))) == 100
