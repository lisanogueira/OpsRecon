"""Etapa 1: valida o arquivo e isola em quarentena o que foge do contrato."""

from __future__ import annotations

import os
from typing import Any

from botocore.exceptions import ClientError

from opsrecon.observability import emit_metrics, get_logger, instrumented
from opsrecon.schema import SchemaError, parse_file, validate_records
from opsrecon.storage import IncomingFile, client, get_json, put_json

ERRORS_IN_STATE = 10  # o estado do Step Functions tem limite de 256 KB
_MISSING = {"404", "NoSuchKey", "NoSuchVersion", "NotFound"}


class _AlreadyQuarantined(Exception):
    """A versão de origem já foi removida e o registro de erros continua no bucket."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("arquivo já estava em quarentena")
        self.errors = errors


def _is_missing(exc: ClientError) -> bool:
    return exc.response.get("Error", {}).get("Code", "") in _MISSING


def _errors_key(file: IncomingFile) -> str:
    return f"{file.quarantine_key}.errors.json"


def _recorded_errors(file: IncomingFile) -> list[str] | None:
    try:
        document = get_json(file.bucket, _errors_key(file))
    except ClientError as exc:
        if _is_missing(exc):
            return None
        raise
    errors = document.get("errors") if isinstance(document, dict) else None
    if not isinstance(errors, list):
        return None
    return [str(item) for item in errors]


def _check(file: IncomingFile) -> int:
    if file.business_date is None:
        raise SchemaError(["caminho fora do padrão incoming/AAAA-MM-DD/arquivo"])
    limit_mb = int(os.environ.get("MAX_FILE_MB", "20"))
    if file.size > limit_mb * 1024 * 1024:
        raise SchemaError([f"arquivo acima do limite de {limit_mb} MB"])
    try:
        body = file.read()
    except ClientError as exc:
        recorded = _recorded_errors(file) if _is_missing(exc) else None
        if recorded is not None:
            raise _AlreadyQuarantined(recorded) from exc
        raise
    records = parse_file(body, file.extension)
    validate_records(records)
    return len(records)


def _delete_source(file: IncomingFile) -> None:
    """Remove só a versão que disparou o fluxo.

    No bucket versionado, apagar sem VersionId cria um delete marker e esconde
    um upload mais novo da mesma chave.
    """
    request: dict[str, str] = {"Bucket": file.bucket, "Key": file.key}
    if file.version_id:
        request["VersionId"] = file.version_id
    client("s3").delete_object(**request)


def _quarantine(file: IncomingFile, errors: list[str]) -> None:
    """Copia, registra os erros e só então remove a versão de origem.

    Nessa ordem, uma falha no meio nunca perde o arquivo. Se a versão já foi
    removida, a etapa seguinte reconhece o registro de erros e não falha.
    """
    s3 = client("s3")
    try:
        s3.copy_object(
            Bucket=file.bucket,
            Key=file.quarantine_key,
            CopySource=file.location,
            TaggingDirective="REPLACE",  # dispensa permissão de leitura de tags
        )
    except ClientError as exc:
        # A tentativa anterior já copiou e apagou a versão. O registro basta.
        if _is_missing(exc) and _recorded_errors(file) is not None:
            return
        raise
    put_json(
        file.bucket,
        _errors_key(file),
        {"source_key": file.key, "version_id": file.version_id, "errors": errors},
    )
    _delete_source(file)


def _rejected(base: dict, file: IncomingFile, errors: list[str]) -> dict:
    return {
        **base,
        "valid": False,
        "quarantine_key": file.quarantine_key,
        "errors": errors[:ERRORS_IN_STATE],
    }


@instrumented("validate")
def handler(event: dict, context: Any = None) -> dict:
    file = IncomingFile.from_event(event["detail"])
    base = {"bucket": file.bucket, "key": file.key, "file_name": file.name}
    try:
        rows = _check(file)
    except _AlreadyQuarantined as exc:
        get_logger().info("file_already_quarantined", extra={"key": file.key})
        return _rejected(base, file, exc.errors)
    except SchemaError as exc:
        _quarantine(file, exc.errors)
        get_logger().warning(
            "file_quarantined", extra={"key": file.key, "error_count": len(exc.errors)}
        )
        emit_metrics({"FilesQuarantined": (1, "Count")})
        return _rejected(base, file, exc.errors)
    get_logger().info("file_valid", extra={"key": file.key, "rows": rows})
    emit_metrics({"RecordsReceived": (rows, "Count")})
    return {**base, "valid": True, "business_date": file.business_date}
