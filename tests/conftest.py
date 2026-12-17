import os

# Antes de qualquer import do boto3: credenciais falsas, nunca a conta real.
os.environ.update(
    AWS_ACCESS_KEY_ID="testing",
    AWS_SECRET_ACCESS_KEY="testing",
    AWS_SESSION_TOKEN="testing",
    AWS_REGION="us-east-1",
    AWS_DEFAULT_REGION="us-east-1",
    ENVIRONMENT="test",
)
os.environ.pop("AWS_PROFILE", None)

import boto3
import pytest
from moto import mock_aws

from opsrecon import storage

BUCKET = "opsrecon-test"
DAY = "2026-12-17"


def make_row(operation_id="OP-1", source="INTERNAL", **changes):
    return {
        "operation_id": operation_id,
        "source": source,
        "trade_date": DAY,
        "account_id": "ACC0001",
        "asset": "ALFA3",
        "side": "BUY",
        "quantity": "100",
        "unit_price": "10.50",
        "gross_amount": "1050.00",
        "currency": "BRL",
        **changes,
    }


def make_pair(operation_id="OP-1", **custodian_changes):
    return [
        make_row(operation_id),
        make_row(operation_id, "CUSTODIAN", **custodian_changes),
    ]


class Aws:
    """Conta simulada, com bucket versionado e uma fila lendo o tópico."""

    def __init__(self):
        self.s3 = boto3.client("s3")
        self.s3.create_bucket(Bucket=BUCKET)
        self.s3.put_bucket_versioning(Bucket=BUCKET, VersioningConfiguration={"Status": "Enabled"})
        sns, self.sqs = boto3.client("sns"), boto3.client("sqs")
        self.topic = sns.create_topic(Name="reports")["TopicArn"]
        self.queue = self.sqs.create_queue(QueueName="inbox")["QueueUrl"]
        arn = self.sqs.get_queue_attributes(QueueUrl=self.queue, AttributeNames=["QueueArn"])
        sns.subscribe(TopicArn=self.topic, Protocol="sqs", Endpoint=arn["Attributes"]["QueueArn"])

    def upload(self, key, body):
        """Envia o arquivo e devolve o estado que o Step Functions montaria."""
        response = self.s3.put_object(Bucket=BUCKET, Key=key, Body=body)
        return {
            "execution": "test",
            "detail": {
                "bucket": {"name": BUCKET},
                "object": {
                    "key": key,
                    "size": len(body),
                    "etag": response["ETag"].strip('"'),
                    "version-id": response["VersionId"],
                },
            },
        }

    def read(self, key):
        return self.s3.get_object(Bucket=BUCKET, Key=key)["Body"].read()

    def keys(self):
        listing = self.s3.list_objects_v2(Bucket=BUCKET)
        return {o["Key"] for o in listing.get("Contents", [])}

    def messages(self):
        response = self.sqs.receive_message(QueueUrl=self.queue, MaxNumberOfMessages=10)
        return [m["Body"] for m in response.get("Messages", [])]


@pytest.fixture
def aws(monkeypatch):
    storage.client.cache_clear()
    with mock_aws():
        account = Aws()
        monkeypatch.setenv("REPORTS_TOPIC_ARN", account.topic)
        yield account
    storage.client.cache_clear()
