import os
import time

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError, EndpointConnectionError


def initialize():
    client = boto3.client("s3", endpoint_url=os.environ["S3_ENDPOINT"],
                          config=Config(connect_timeout=2, read_timeout=4, retries={"max_attempts": 0}))
    bucket = os.environ["S3_BUCKET"]
    for _ in range(30):
        try:
            client.head_bucket(Bucket=bucket)
            return
        except EndpointConnectionError:
            time.sleep(2)
        except ClientError as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
                raise
            region = client.meta.region_name
            location = {"CreateBucketConfiguration": {"LocationConstraint": region}} if region != "us-east-1" else {}
            client.create_bucket(Bucket=bucket, **location)
            return
    raise RuntimeError("Object storage did not become available.")


if __name__ == "__main__":
    initialize()
