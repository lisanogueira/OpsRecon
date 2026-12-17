"""Etapa 4: publica o relatório e avisa pelo SNS."""

from __future__ import annotations

import os
from typing import Any

from opsrecon.observability import get_logger, instrumented
from opsrecon.report import render_html, render_message, render_quarantine_message
from opsrecon.storage import client, get_json, put, report_key


def _publish(subject: str, message: str) -> None:
    client("sns").publish(
        TopicArn=os.environ["REPORTS_TOPIC_ARN"], Subject=subject, Message=message
    )


@instrumented("notify")
def handler(event: dict, context: Any = None) -> dict:
    validation = event["validation"]
    if not validation["valid"]:
        _publish(*render_quarantine_message(validation))
        return {"status": "QUARANTINED", "quarantine_key": validation["quarantine_key"]}

    result = event["reconciliation"]
    bucket = result["bucket"]
    business_date, file_name = result["business_date"], result["file_name"]
    summary = get_json(bucket, result["summary_key"])
    # Ausente quando o resumo está desligado ou falhou: o relatório sai sem ele.
    ai_text = (event.get("ai") or {}).get("text")

    key = report_key(business_date, file_name, "report.html")
    html = render_html(business_date, file_name, summary, ai_text)
    put(bucket, key, html.encode(), "text/html; charset=utf-8")

    ttl = int(os.environ.get("REPORT_URL_TTL_SECONDS", "3600"))
    url = client("s3").generate_presigned_url(
        "get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=ttl
    )
    _publish(*render_message({**result, "ai_summary": ai_text}, summary, url, ttl // 60))
    get_logger().info("report_published", extra={"report_key": key})
    return {"status": "RECONCILED", "report_key": key, "breaks": summary["breaks"]}
