"""Logs em JSON e métricas no formato EMF, usando só a biblioteca padrão.

No EMF (Embedded Metric Format) a métrica é uma linha de log. O CloudWatch a
extrai sozinho, então a Lambda não precisa chamar a API PutMetricData.
"""

from __future__ import annotations

import functools
import json
import logging
import os
import sys
import time
from collections.abc import Callable
from typing import Any

NAMESPACE = "OpsRecon"
_RESERVED = set(vars(logging.makeLogRecord({}))) | {"message", "asctime"}
_context: dict[str, Any] = {}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "message": record.getMessage(),
            **_context,
        }
        payload.update({k: v for k, v in vars(record).items() if k not in _RESERVED})
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


class _StdoutHandler(logging.StreamHandler):
    """Resolve sys.stdout a cada escrita (a Lambda e o pytest o substituem)."""

    def emit(self, record: logging.LogRecord) -> None:
        self.stream = sys.stdout
        super().emit(record)


def get_logger() -> logging.Logger:
    logger = logging.getLogger("opsrecon")
    if not logger.handlers:
        handler = _StdoutHandler()
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
        logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))
        logger.propagate = False
    return logger


def emit_metrics(metrics: dict[str, tuple[float, str]]) -> None:
    """Publica métricas. Ex.: ``{"Breaks": (12, "Count")}``."""
    document = {
        "_aws": {
            "Timestamp": int(time.time() * 1000),
            "CloudWatchMetrics": [
                {
                    "Namespace": NAMESPACE,
                    "Dimensions": [["Environment"]],
                    "Metrics": [{"Name": n, "Unit": u} for n, (_, u) in metrics.items()],
                }
            ],
        },
        "Environment": os.environ.get("ENVIRONMENT", "local"),
        **{name: value for name, (value, _) in metrics.items()},
    }
    print(json.dumps(document), flush=True)


def instrumented(step: str) -> Callable:
    """Adiciona contexto aos logs e registra início, fim e erro do handler."""

    def decorator(func: Callable[[dict, Any], dict]) -> Callable[[dict, Any], dict]:
        @functools.wraps(func)
        def wrapper(event: dict, context: Any = None) -> dict:
            _context.clear()
            _context.update(
                step=step,
                request_id=getattr(context, "aws_request_id", None),
                execution=event.get("execution"),
            )
            logger = get_logger()
            started = time.perf_counter()
            logger.info("step_started")
            try:
                result = func(event, context)
            except Exception:
                logger.exception("step_failed")
                raise
            elapsed = round((time.perf_counter() - started) * 1000)
            logger.info("step_finished", extra={"duration_ms": elapsed})
            return result

        return wrapper

    return decorator
