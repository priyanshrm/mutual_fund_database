import os
import sys
from pathlib import Path

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

PROJECT_DIR = Path(__file__).resolve().parents[1]
DB_PATH = PROJECT_DIR / "database" / "mutual_fund_database.db"

BUCKET = "mutual-fund-database"
OBJECT_KEY = "mutual_fund_database.db"


def get_client():
    account_id = os.environ.get("R2_ACCOUNT_ID")
    access_key = os.environ.get("R2_ACCESS_KEY_ID")
    secret_key = os.environ.get("R2_SECRET_ACCESS_KEY")

    if not all([account_id, access_key, secret_key]):
        raise RuntimeError("Missing R2 credentials in environment.")

    return boto3.client(
        "s3",
        endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name="auto",
        config=Config(signature_version="s3v4"),
    )


def download_database(s3):
    try:
        s3.head_object(Bucket=BUCKET, Key=OBJECT_KEY)

    except ClientError as error:
        status = error.response.get("ResponseMetadata", {}).get(
            "HTTPStatusCode"
        )

        if status != 404:
            raise

        if DB_PATH.exists():
            print("R2 database not found. Using existing local database as seed.")
            return

        raise FileNotFoundError("No database exists locally or in R2.")

    temporary_path = DB_PATH.with_name(DB_PATH.name + ".download")
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    s3.download_file(BUCKET, OBJECT_KEY, str(temporary_path))
    temporary_path.replace(DB_PATH)

    print("Latest database downloaded from R2.")


def upload_database(s3):
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Database not found: {DB_PATH}")

    s3.upload_file(str(DB_PATH), BUCKET, OBJECT_KEY)

    remote = s3.head_object(Bucket=BUCKET, Key=OBJECT_KEY)

    if remote["ContentLength"] != DB_PATH.stat().st_size:
        raise RuntimeError("R2 upload verification failed.")

    print(
        f"Database uploaded and verified: "
        f"{DB_PATH.stat().st_size / (1024 * 1024):.2f} MB"
    )


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ["download", "upload"]:
        print("Usage: python scripts/06_sync_database_r2.py download|upload")
        sys.exit(1)

    s3 = get_client()

    if sys.argv[1] == "download":
        download_database(s3)
    else:
        upload_database(s3)


if __name__ == "__main__":
    main()
