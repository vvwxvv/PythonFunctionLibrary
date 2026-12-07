#!/usr/bin/env python3
"""
r2_object_exporter.py — core R2 listing/export logic.

Credentials (account id, access key, secret key) come from .env — these
are the same across all buckets on the account.

bucket_name and public_base_url are ALWAYS passed in as function
arguments, never read from .env, since each bucket has its own public
URL (custom domain or r2.dev subdomain).

list_r2_objects()          -> list[dict] of {title, url, size, last_modified}
export_r2_objects_to_csv() -> writes title,url pairs to a CSV, returns its path
"""

import os
import csv
from datetime import datetime

import boto3
from dotenv import load_dotenv
from botocore.config import Config
from botocore.exceptions import ClientError

load_dotenv()

R2_ACCOUNT_ID = os.getenv("R2_ACCOUNT_ID")
R2_ACCESS_KEY_ID = os.getenv("R2_ACCESS_KEY_ID")
R2_SECRET_ACCESS_KEY = os.getenv("R2_SECRET_ACCESS_KEY")


def _validate_env() -> None:
    missing = [
        name for name, val in [
            ("R2_ACCOUNT_ID", R2_ACCOUNT_ID),
            ("R2_ACCESS_KEY_ID", R2_ACCESS_KEY_ID),
            ("R2_SECRET_ACCESS_KEY", R2_SECRET_ACCESS_KEY),
        ] if not val
    ]
    if missing:
        raise RuntimeError(
            f"Missing required env vars: {', '.join(missing)}. Check your .env file."
        )


def list_r2_objects(bucket_name: str, public_base_url: str) -> list[dict]:
    """
    List all objects in an R2 bucket and return their public web URLs + titles.

    Args:
        bucket_name: R2 bucket to list (typed in by the user each run).
        public_base_url: This bucket's public domain, e.g.
            "https://pub-xxxxxxxx.r2.dev" or "https://cdn.yoursite.com"
            (typed in by the user each run — different per bucket).
    """
    _validate_env()

    if not bucket_name:
        raise ValueError("bucket_name is required.")
    if not public_base_url:
        raise ValueError("public_base_url is required.")

    public_base_url = public_base_url.rstrip("/")

    s3 = boto3.client(
        "s3",
        endpoint_url=f"https://{R2_ACCOUNT_ID}.r2.cloudflarestorage.com",
        aws_access_key_id=R2_ACCESS_KEY_ID,
        aws_secret_access_key=R2_SECRET_ACCESS_KEY,
        region_name="auto",
        config=Config(signature_version="s3v4"),
    )

    results: list[dict] = []
    continuation_token = None

    try:
        while True:
            kwargs = {"Bucket": bucket_name}
            if continuation_token:
                kwargs["ContinuationToken"] = continuation_token

            print(f"Listing objects in '{bucket_name}'"
                  + (" (continuing...)" if continuation_token else "..."))
            response = s3.list_objects_v2(**kwargs)

            for obj in response.get("Contents", []):
                key = obj["Key"]
                if key.endswith("/"):
                    continue
                results.append({
                    "title": key.split("/")[-1],
                    "url": f"{public_base_url}/{key}",
                    "size": obj["Size"],
                    "last_modified": obj["LastModified"],
                })

            if response.get("IsTruncated"):
                continuation_token = response.get("NextContinuationToken")
            else:
                break

    except ClientError as e:
        raise RuntimeError(f"Failed to list R2 objects: {e}") from e

    print(f"Found {len(results)} object(s).")
    return results


def export_r2_objects_to_csv(bucket_name: str, public_base_url: str, output_folder: str) -> str:
    """
    List objects in the given R2 bucket and write them to a CSV
    (columns: title, url) inside output_folder.

    Returns the full path of the CSV file written.
    """
    if not output_folder:
        raise ValueError("output_folder is required.")
    if not os.path.isdir(output_folder):
        raise ValueError(f"Output folder does not exist: {output_folder}")

    objects = list_r2_objects(bucket_name, public_base_url)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_bucket = "".join(c if c.isalnum() or c in "-_" else "_" for c in bucket_name)
    csv_path = os.path.join(output_folder, f"{safe_bucket}_objects_{timestamp}.csv")

    print(f"Writing CSV to {csv_path}")
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["title", "url"])
        for obj in objects:
            writer.writerow([obj["title"], obj["url"]])

    return csv_path