"""AWS Lambda entry point (API Gateway / Function URL).

Set DATA_DIR=/tmp/data_copilot (Lambda's only writable path). Note /tmp is
per-instance: for multi-instance durability, swap DATA_DIR for a mounted EFS
volume, or move dataset storage to S3 (see README → Roadmap).
"""
from mangum import Mangum

from app.main import app

handler = Mangum(app, lifespan="off")
