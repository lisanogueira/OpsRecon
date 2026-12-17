"""Contrato do arquivo de entrada: leitura e validação.

Não importa pandas de propósito: a Lambda de validação fica leve e sem layer.
"""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import date

SOURCES = ("INTERNAL", "CUSTODIAN")
NUMERIC_COLUMNS = ("quantity", "unit_price", "gross_amount")
MAX_REPORTED_ERRORS = 100

_NUMBER = re.compile(r"\d{1,14}(\.\d{1,8})?")
_PATTERNS = {
    "operation_id": re.compile(r"[A-Za-z0-9_.\-]{1,64}"),
    "source": re.compile("|".join(SOURCES)),
    "trade_date": re.compile(r"\d{4}-\d{2}-\d{2}"),
    "account_id": re.compile(r"[A-Za-z0-9_.\-]{1,32}"),
    "asset": re.compile(r"[A-Z0-9_.\-]{1,32}"),
    "side": re.compile("BUY|SELL"),
    "quantity": _NUMBER,
    "unit_price": _NUMBER,
    "gross_amount": _NUMBER,
    "currency": re.compile("[A-Z]{3}"),
}
COLUMNS = tuple(_PATTERNS)


class SchemaError(Exception):
    """O arquivo não respeita o contrato e deve ir para a quarentena."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors[:3]))
        self.errors = errors


def is_iso_date(value: str) -> bool:
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _read_csv(text: str) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    try:
        header = reader.fieldnames or []
        if len(set(header)) != len(header):
            raise SchemaError(["cabeçalho com colunas repetidas"])
        rows = list(reader)
    except csv.Error as exc:
        raise SchemaError([f"CSV malformado na linha {reader.line_num}: {exc}"]) from exc
    missing = [c for c in COLUMNS if c not in header]
    if missing:
        raise SchemaError([f"colunas ausentes: {', '.join(missing)}"])
    broken = [n for n, row in enumerate(rows, 1) if None in row or None in row.values()]
    if broken:
        raise SchemaError(
            [f"registro {n}: número de campos difere do cabeçalho" for n in broken][
                :MAX_REPORTED_ERRORS
            ]
        )
    return rows


def _reject_constant(value: str) -> None:
    raise ValueError(f"constante inválida {value}")


def _read_json(text: str) -> list[dict[str, str]]:
    try:
        # Números ficam como texto para não perder casas decimais em float.
        data = json.loads(text, parse_float=str, parse_int=str, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as exc:
        raise SchemaError([f"JSON malformado: {exc}"]) from exc
    if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
        raise SchemaError(["o JSON deve ser uma lista de objetos"])
    return data


def parse_file(body: bytes, extension: str) -> list[dict[str, str]]:
    """Lê CSV ou JSON e devolve os registros só com as colunas do contrato."""
    readers = {"csv": _read_csv, "json": _read_json}
    if extension not in readers:
        raise SchemaError([f"extensão não suportada: {extension or 'nenhuma'}"])
    try:
        text = body.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SchemaError(["o arquivo não está em UTF-8"]) from exc
    rows = readers[extension](text)
    return [
        {c: "" if row.get(c) is None else str(row[c]).strip() for c in COLUMNS} for row in rows
    ]


def validate_records(records: list[dict[str, str]]) -> None:
    """Levanta SchemaError com todos os problemas encontrados (até o limite)."""
    if not records:
        raise SchemaError(["arquivo sem registros"])
    errors: list[str] = []
    for number, record in enumerate(records, 1):
        for column, pattern in _PATTERNS.items():
            value = record[column]
            valid = pattern.fullmatch(value) is not None
            if valid and column == "trade_date":
                valid = is_iso_date(value)
            elif valid and column in NUMERIC_COLUMNS:
                valid = value.strip("0.") != ""  # zero não é uma operação
            if not valid:
                errors.append(f"registro {number}: {column} inválido ({value[:40]!r})")
        if len(errors) >= MAX_REPORTED_ERRORS:
            raise SchemaError(errors[:MAX_REPORTED_ERRORS])
    present = {r["source"] for r in records}
    errors += [f"nenhum registro com source={s}" for s in SOURCES if s not in present]
    if errors:
        raise SchemaError(errors[:MAX_REPORTED_ERRORS])
