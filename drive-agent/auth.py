import os

from google.oauth2 import service_account


def get_delegated_credentials(admin_email: str, scopes: list[str]):
    """
    Return delegated credentials using a service account with admin privileges.
    """
    service_account_file_path = os.getenv("SERVICE_ACCOUNT_FILE")
    credentials = service_account.Credentials.from_service_account_file(
        service_account_file_path, scopes=scopes
    )
    delegated_credentials = credentials.with_subject(admin_email)

    return delegated_credentials
