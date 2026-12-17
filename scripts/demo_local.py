#!/usr/bin/env python3
"""Roda o fluxo completo na sua máquina, com a AWS simulada pelo moto.

Não precisa de conta na AWS. Grava o relatório em data/demo/report.html.
"""

from __future__ import annotations

import os
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]

# Credenciais falsas: garante que nada chegue a uma conta real.
os.environ.update(
    AWS_ACCESS_KEY_ID="testing",
    AWS_SECRET_ACCESS_KEY="testing",
    AWS_SESSION_TOKEN="testing",
    AWS_REGION="us-east-1",
    AWS_DEFAULT_REGION="us-east-1",
)
os.environ.pop("AWS_PROFILE", None)

import boto3  # noqa: E402
from moto import mock_aws  # noqa: E402

from generate_data import generate, write  # noqa: E402
from opsrecon.handlers import notify, reconcile, validate  # noqa: E402


@mock_aws
def main() -> None:
    day = date.today().isoformat()
    output = ROOT / "data" / "demo"
    source = output / "operacoes.csv"
    rows, _ = generate(operations=1000, break_rate=0.05, day=day, seed=42)
    write(rows, source)

    s3 = boto3.client("s3", region_name="us-east-1")
    s3.create_bucket(Bucket="demo")
    topic = boto3.client("sns", region_name="us-east-1").create_topic(Name="reports")
    os.environ["REPORTS_TOPIC_ARN"] = topic["TopicArn"]
    key = f"incoming/{day}/operacoes.csv"
    s3.put_object(Bucket="demo", Key=key, Body=source.read_bytes())

    state = {"execution": "demo", "detail": {"bucket": {"name": "demo"}, "object": {"key": key}}}
    state["validation"] = validate.handler(state)
    state["reconciliation"] = reconcile.handler(state)
    result = notify.handler(state)

    for name, object_key in {
        "report.html": result["report_key"],
        "result.parquet": state["reconciliation"]["result_key"],
    }.items():
        s3.download_file("demo", object_key, str(output / name))
    print(f"\nRelatório: {output / 'report.html'}")


if __name__ == "__main__":
    main()
