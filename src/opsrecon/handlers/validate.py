"""Etapa 1: valida o arquivo e isola em quarentena o que foge do contrato."""

from __future__ import annotations

import os
from typing import Any

from opsrecon.observability import emit_metrics, get_logger, instrumented
from opsrecon.schema import SchemaError, parse_file, validate_records
from opsrecon.storage import IncomingFile, client, put_json

ERRORS_IN_STATE = 10  # o estado do Step Functions tem limite de 256 KB


def _check(file: IncomingFile) -> int:
    if file.business_date is None:
        raise SchemaError(["caminho fora do padrão incoming/AAAA-MM-DD/arquivo"])
    limit_mb = int(os.environ.get("MAX_FILE_MB", "20"))
    if file.size > limit_mb * 1024 * 1024:
        raise SchemaError([f"arquivo acima do limite de {limit_mb} MB"])
    records = parse_file(file.read(), file.extension)
    validate_records(records)
    return len(records)


def _quarantine(file: IncomingFile, errors: list[str]) -> None:
    """Copia, registra os erros e só então remove a origem.

    Nessa ordem, uma falha no meio nunca perde o arquivo, e repetir a etapa é seguro.
    """
    s3 = client("s3")
    s3.copy_object(
        Bucket=file.bucket,
        Key=file.quarantine_key,
        CopySource=file.location,
        TaggingDirective="REPLACE",  # dispensa permissão de leitura de tags
    )
    put_json(
        file.bucket,
        f"{file.quarantine_key}.errors.json",
        {"source_key": file.key, "version_id": file.version_id, "errors": errors},
    )
    s3.delete_object(Bucket=file.bucket, Key=file.key)


@instrumented("validate")
def handler(event: dict, context: Any = None) -> dict:
    file = IncomingFile.from_event(event["detail"])
    base = {"bucket": file.bucket, "key": file.key, "file_name": file.name}
    try:
        rows = _check(file)
    except SchemaError as exc:
        _quarantine(file, exc.errors)
        get_logger().warning(
            "file_quarantined", extra={"key": file.key, "error_count": len(exc.errors)}
        )
        emit_metrics({"FilesQuarantined": (1, "Count")})
        return {
            **base,
            "valid": False,
            "quarantine_key": file.quarantine_key,
            "errors": exc.errors[:ERRORS_IN_STATE],
        }
    get_logger().info("file_valid", extra={"key": file.key, "rows": rows})
    emit_metrics({"RecordsReceived": (rows, "Count")})
    return {**base, "valid": True, "business_date": file.business_date}
