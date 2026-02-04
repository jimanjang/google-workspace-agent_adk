# Secret Manager utility functions

import os

from google.cloud import secretmanager
from typing import Optional

import dotenv

dotenv.load_dotenv()

PROJECT_ID = os.getenv("GOOGLE_CLOUD_PROJECT", "")


def get_secret(secret_id: str) -> Optional[str]:
    client = secretmanager.SecretManagerServiceClient()

    name = f"projects/{PROJECT_ID}/secrets/{secret_id}/versions/latest"

    response = client.access_secret_version(request={"name": name})
    return response.payload.data.decode("utf-8")
