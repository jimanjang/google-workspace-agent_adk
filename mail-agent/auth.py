import json
import os

from google.oauth2 import service_account


def get_delegated_credentials(user_email: str, scopes: list[str]):
    """
    Return delegated credentials using a service account with admin privileges.
    """
    # Option 1: JSON 문자열에서 로드 (Cloud Run)
    service_account_json = os.getenv("SERVICE_ACCOUNT_JSON")
    if service_account_json:
        service_account_info = json.loads(service_account_json)
        credentials = service_account.Credentials.from_service_account_info(
            service_account_info, scopes=scopes
        )
    else:
        # Option 2: 파일에서 로드 (로컬)
        service_account_file_path = os.getenv("SERVICE_ACCOUNT_FILE")
        if service_account_file_path and os.path.exists(service_account_file_path):
            credentials = service_account.Credentials.from_service_account_file(
                service_account_file_path, scopes=scopes
            )
        else:
            raise ValueError(
                "SERVICE_ACCOUNT_JSON or SERVICE_ACCOUNT_FILE environment variable must be set"
            )

    delegated_credentials = credentials.with_subject(user_email)
    return delegated_credentials
