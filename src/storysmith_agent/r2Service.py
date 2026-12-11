import sys
import uuid
from urllib.parse import quote
import os

import boto3
from botocore.exceptions import ClientError

AWS_ACCESS_KEY_ID = os.environ.get("AWS_ACCESS_KEY_ID")
AWS_SECRET_ACCESS_KEY = os.environ.get("AWS_SECRET_ACCESS_KEY")

s3 = boto3.client(
    service_name="s3",
    endpoint_url="https://b865feb37077ffccfe5e7ee448539531.r2.cloudflarestorage.com",
    aws_access_key_id=AWS_ACCESS_KEY_ID,
    aws_secret_access_key=AWS_SECRET_ACCESS_KEY,
    region_name="auto",
)

BUCKET = "newzloop"
# The bucket's public address. For now the r2.dev dev URL; later https://media.newzloop.app (custom domain).
PUBLIC_BASE_URL = "https://media.newzloop.app"


def upload_reel(path: str) -> str:
    """Uploads a video under a random key and returns its permanent public URL."""
    key = f"reels/{uuid.uuid4()}.mp4"  # random: nobody can guess other reels' URLs
    s3.upload_file(path, BUCKET, key, ExtraArgs={"ContentType": "video/mp4"})  # so browsers play it, not download it
    return public_url(key)


def public_url(key: str) -> str:
    """The permanent public URL of an object: no call to R2, just the public address plus the key."""
    return f"{PUBLIC_BASE_URL}/{quote(key)}"


if __name__ == "__main__":
    print("url ===> ", public_url("Screenshot 2026-12-10 at 14.56.32.png"))
