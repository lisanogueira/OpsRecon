"""Etapa 3 (opcional): resumo das divergências com o Bedrock."""

from __future__ import annotations

import os
from typing import Any

from opsrecon.ai_summary import generate
from opsrecon.observability import instrumented
from opsrecon.storage import client, get_json


@instrumented("summarize")
def handler(event: dict, context: Any = None) -> dict:
    result = event["reconciliation"]
    summary = get_json(result["bucket"], result["summary_key"])
    if summary["breaks"] == 0:
        return {"text": None}  # nada a resumir, não gasta chamada
    text = generate(
        client("bedrock-runtime"),
        os.environ["BEDROCK_MODEL_ID"],
        result["business_date"],
        summary,
    )
    return {"text": text}
