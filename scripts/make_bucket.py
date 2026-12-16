"""Creates the raw-pages bucket (idempotent) with a 30-day expiry on archived pages."""

import os

import boto3
from botocore.exceptions import ClientError

s3 = boto3.client(
    "s3",
    endpoint_url=os.environ.get("S3_ENDPOINT", "http://127.0.0.1:9110"),
    aws_access_key_id=os.environ.get("S3_ACCESS_KEY", "monitor"),
    aws_secret_access_key=os.environ.get("S3_SECRET_KEY", "monitor-local-only"),
    region_name="us-east-1",
)
try:
    s3.create_bucket(Bucket="raw-pages")
except ClientError as e:
    if e.response["Error"]["Code"] not in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
        raise
s3.put_bucket_lifecycle_configuration(
    Bucket="raw-pages",
    LifecycleConfiguration={
        "Rules": [{"ID": "expire", "Status": "Enabled", "Filter": {"Prefix": ""}, "Expiration": {"Days": 30}}]
    },
)
print("bucket raw-pages ready")
