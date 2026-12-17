import json
from urllib.parse import parse_qs, urlparse

import pytest
from botocore.exceptions import ClientError

from conftest import BUCKET, DAY, make_pair, make_row
from opsrecon import storage
from opsrecon.handlers import notify, reconcile, summarize, validate

KEY = f"incoming/{DAY}/ops.json"
ROWS = [*make_pair("OP-1"), *make_pair("OP-2", gross_amount="1060.00"), make_row("OP-3")]


class FakeBedrock:
    def __init__(self, text="Duas divergências.", stop="end_turn"):
        self.text, self.stop, self.calls = text, stop, []

    def converse(self, **kwargs):
        self.calls.append(kwargs)
        content = [{"text": self.text}] if self.text else []
        return {"stopReason": self.stop, "output": {"message": {"content": content}}}


@pytest.fixture
def bedrock(aws, monkeypatch):
    fake, real = FakeBedrock(), storage.client
    monkeypatch.setenv("BEDROCK_MODEL_ID", "model")
    monkeypatch.setattr(summarize, "client", lambda s: fake if s == "bedrock-runtime" else real(s))
    return fake


def run_until_reconciled(aws, rows=ROWS):
    state = aws.upload(KEY, json.dumps(rows).encode())
    state["validation"] = validate.handler(state)
    state["reconciliation"] = reconcile.handler(state)
    return state


def test_full_flow(aws, bedrock):
    state = run_until_reconciled(aws)
    state["ai"] = summarize.handler(state)
    result = notify.handler(state)

    folder = f"date={DAY}/file=ops.json"
    assert aws.keys() == {
        KEY,
        f"processed/{folder}/result.parquet",
        f"reports/{folder}/summary.json",
        f"reports/{folder}/report.html",
    }
    assert (result["status"], result["breaks"]) == ("RECONCILED", 2)
    html = aws.read(result["report_key"]).decode()
    assert "Duas divergências." in html and "OP-3" in html and "BRL 1.060,00" in html

    (message,) = aws.messages()
    assert "Divergentes: 2" in json.loads(message)["Message"]
    url = urlparse(json.loads(message)["Message"].splitlines()[-1])
    assert url.scheme == "https"
    assert parse_qs(url.query)["X-Amz-Expires"] == ["3600"]


def test_report_goes_out_without_ai(aws):
    state = run_until_reconciled(aws)
    state["ai_error"] = {"Error": "ThrottlingException"}
    html = aws.read(notify.handler(state)["report_key"]).decode()
    assert "gerado por IA" not in html


def test_reprocessing_does_not_create_new_objects(aws):
    run_until_reconciled(aws)
    before = aws.keys()
    run_until_reconciled(aws)
    assert aws.keys() == before


def test_execution_reads_the_version_that_triggered_it(aws):
    state = aws.upload(KEY, json.dumps(ROWS).encode())
    aws.upload(KEY, b"outra coisa")
    assert validate.handler(state)["valid"] is True


@pytest.mark.parametrize(
    "key",
    [KEY, "incoming/ops.json", "incoming/2026-02-30/ops.json", f"incoming/{DAY}/sub/a b.json"],
)
def test_invalid_file_moves_to_quarantine(aws, key):
    state = aws.upload(key, b"[]")
    state["validation"] = result = validate.handler(state)
    assert result["valid"] is False
    assert aws.keys() == {result["quarantine_key"], result["quarantine_key"] + ".errors.json"}
    assert aws.read(result["quarantine_key"]) == b"[]"

    assert notify.handler(state)["status"] == "QUARANTINED"
    assert result["quarantine_key"] in json.loads(aws.messages()[0])["Message"]

    # Uma nova tentativa do Step Functions chega ao mesmo resultado.
    assert validate.handler(state) == result


def test_quarantine_deletes_only_the_triggering_version(aws):
    bad = b"[]"
    state = aws.upload(KEY, bad)
    good = json.dumps(make_pair()).encode()
    aws.upload(KEY, good)

    result = validate.handler(state)

    assert result["valid"] is False
    assert aws.read(KEY) == good
    assert aws.read(result["quarantine_key"]) == bad
    with pytest.raises(ClientError) as caught:
        aws.s3.get_object(
            Bucket=BUCKET, Key=KEY, VersionId=state["detail"]["object"]["version-id"]
        )
    assert caught.value.response["Error"]["Code"] in {"NoSuchVersion", "404", "NoSuchKey"}


def test_quarantine_without_version_id_removes_the_current_object(aws):
    state = aws.upload(KEY, b"[]")
    del state["detail"]["object"]["version-id"]

    result = validate.handler(state)
    names = aws.keys()

    assert result["valid"] is False
    assert KEY not in names


def test_oversized_file_is_not_read(aws, monkeypatch):
    monkeypatch.setenv("MAX_FILE_MB", "0")
    result = validate.handler(aws.upload(KEY, json.dumps(ROWS).encode()))
    assert "limite" in result["errors"][0]


def test_model_never_receives_account_ids(aws, bedrock):
    summarize.handler(run_until_reconciled(aws))
    sent = json.dumps(bedrock.calls)
    assert "OP-3" in sent and "ACC0001" not in sent


def test_no_breaks_skips_the_model(aws, bedrock):
    assert summarize.handler(run_until_reconciled(aws, make_pair())) == {"text": None}
    assert bedrock.calls == []


@pytest.mark.parametrize(("text", "stop"), [("cortado", "max_tokens"), ("", "end_turn")])
def test_bad_model_answer_is_an_error(aws, bedrock, text, stop):
    bedrock.text, bedrock.stop = text, stop
    with pytest.raises(RuntimeError):
        summarize.handler(run_until_reconciled(aws))


def test_report_escapes_model_output(aws):
    state = run_until_reconciled(aws)
    state["ai"] = {"text": "<script>alert(1)</script>"}
    html = aws.read(notify.handler(state)["report_key"]).decode()
    assert "<script>" not in html


def test_logs_are_json_and_metrics_use_emf(aws, capsys):
    run_until_reconciled(aws)
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert all(e["execution"] == "test" for e in lines if "message" in e)
    metrics = {k: v for e in lines if "_aws" in e for k, v in e.items()}
    assert (metrics["Breaks"], metrics["Environment"]) == (2, "test")


def test_failures_are_logged_and_raised(aws, capsys):
    state = {"detail": {"bucket": {"name": BUCKET}, "object": {"key": KEY, "size": 1}}}
    with pytest.raises(Exception, match="NoSuchKey"):
        validate.handler(state)
    last = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert (last["message"], last["level"]) == ("step_failed", "ERROR")
