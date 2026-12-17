"""Etapa 2: concilia os dois lados e grava Parquet e agregados."""

from __future__ import annotations

import os
from decimal import Decimal
from typing import Any

from opsrecon.observability import emit_metrics, get_logger, instrumented
from opsrecon.reconciliation import build_summary, reconcile, to_parquet
from opsrecon.schema import parse_file
from opsrecon.storage import IncomingFile, put, put_json, report_key, result_key


@instrumented("reconcile")
def handler(event: dict, context: Any = None) -> dict:
    file = IncomingFile.from_event(event["detail"])
    business_date = event["validation"]["business_date"]
    result = reconcile(
        parse_file(file.read(), file.extension),
        amount_tolerance=Decimal(os.environ.get("AMOUNT_TOLERANCE", "0.01")),
        price_tolerance=Decimal(os.environ.get("PRICE_TOLERANCE", "0")),
    )
    summary = build_summary(result)

    # Chaves determinísticas: reprocessar substitui o resultado, não duplica.
    parquet = result_key(business_date, file.name)
    summary_key = report_key(business_date, file.name, "summary.json")
    put(file.bucket, parquet, to_parquet(result), "application/vnd.apache.parquet")
    put_json(file.bucket, summary_key, summary)

    get_logger().info(
        "file_reconciled", extra={"breaks": summary["breaks"], "result_key": parquet}
    )
    emit_metrics(
        {
            "OperationsReconciled": (summary["total_operations"], "Count"),
            "Breaks": (summary["breaks"], "Count"),
            "MatchRate": (summary["match_rate"], "Percent"),
        }
    )
    return {
        "bucket": file.bucket,
        "file_name": file.name,
        "business_date": business_date,
        "result_key": parquet,
        "summary_key": summary_key,
    }
