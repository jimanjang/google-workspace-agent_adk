import os
import logging
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
import dotenv

dotenv.load_dotenv()
logging.basicConfig(level=logging.INFO)

SCOPES = [
    "https://www.googleapis.com/auth/admin.directory.user.readonly",
    "https://www.googleapis.com/auth/admin.directory.user",
    "https://www.googleapis.com/auth/drive",
]

SERVICE_ACCOUNT_FILE = os.getenv("SERVICE_ACCOUNT_FILE")

if not SERVICE_ACCOUNT_FILE:
    raise RuntimeError("SERVICE_ACCOUNT_FILE 환경 변수가 설정되지 않았습니다.")


# ---------------------------------------------------
# 공통 API 클라이언트 생성 함수
# ---------------------------------------------------


def build_admin_client(admin_email: str):
    """Admin SDK 클라이언트 생성"""
    credentials = service_account.Credentials.from_service_account_file(
        SERVICE_ACCOUNT_FILE, scopes=SCOPES
    ).with_subject(admin_email)

    return build("admin", "directory_v1", credentials=credentials)


def build_drive_client(admin_email: str):
    """Drive API 클라이언트 생성"""
    credentials = service_account.Credentials.from_service_account_file(
        SERVICE_ACCOUNT_FILE, scopes=SCOPES
    ).with_subject(admin_email)

    return build("drive", "v3", credentials=credentials)


def build_drive_client_impersonate(user_email: str):
    credentials = service_account.Credentials.from_service_account_file(
        SERVICE_ACCOUNT_FILE, scopes=SCOPES
    ).with_subject(user_email)

    return build("drive", "v3", credentials=credentials)


from fetch_user import fetch_suspended_users


def fetch_archived_and_delegated_admin_users(
    admin_email: str, domain: str
) -> list[dict]:
    """테스트용 메인 함수"""
    service = build_admin_client(admin_email)

    try:
        results = (
            service.users()
            .list(
                domain=domain,
                query="isDelegatedAdmin=true isArchived=true",
                maxResults=100,
                projection="full",
            )
            .execute()
        )

        users = results.get("users", [])
        return users

    except HttpError as error:
        logging.error(f"An error occurred: {error}")
        return []


from typing import Optional

# 필터링 안되는 필드
# lastLoginTime, recoveryEmail, creationTime, password, agreedToTerms, includeInGlobalAddressList, isMailboxSetup


def fetch_users_with_query(
    admin_email: str, domain: str, query: Optional[str] = None
) -> list[dict]:
    """테스트용 메인 함수"""
    service = build_admin_client(admin_email)

    try:
        results = (
            service.users()
            .list(
                domain=domain,
                query="isEnforcedIn2Sv=True",
                maxResults=100,
                projection="full",
            )
            .execute()
        )

        users = results.get("users", [])
        return users

    except HttpError as error:
        logging.error(f"An error occurred: {error}")
        return []


from fetch_user import fetch_users, filter_users_post_fetch, build_query


def main():

    admin_email = "dev.test@beta.netkillersoft.com"
    domain = "beta.netkillersoft.com"

    # 예시 1: API 쿼리로 orgUnitPath 필터링
    initial_users = fetch_users(
        admin_email=admin_email,
        domain=domain,
        query="orgUnitPath=/laika-test",
    )
    print(f"API에서 가져온 유저: {initial_users}")

    # 전체 유저 조회 (후처리 필터링용)
    total_users = fetch_users(
        admin_email=admin_email,
        domain=domain,
    )

    # 예시 2: API 쿼리로 매니저 필터링 (build_query 사용)
    manager_query = build_query(manager="boss@company.com")
    print(f"매니저 쿼리: {manager_query}")

    # 예시 3: API 쿼리로 직위 필터링 (build_query 사용)
    title_query = build_query(org_title="head")
    print(f"직위 쿼리: {title_query}")

    # 예시 4: API 쿼리로 부서 필터링 (build_query 사용)
    department_query = build_query(org_department="support")
    print(f"부서 쿼리: {department_query}")

    # 예시 5: 후처리 필터링 - 90일 이상 미로그인 유저
    inactive_users = filter_users_post_fetch(
        total_users,
        days_since_last_login=90,
    )
    print(f"90일 이상 미로그인 유저: {len(inactive_users)}명")

    # 예시 6: 후처리 필터링 - 2024년에 로그인한 유저
    login_2024_users = filter_users_post_fetch(
        total_users,
        last_login_after="2024-01-01",
        last_login_before="2024-12-31",
    )
    print(f"2024년에 로그인한 유저: {len(login_2024_users)}명")

    # 예시 7: 후처리 필터링 - 1년 이상 된 계정
    old_accounts = filter_users_post_fetch(
        total_users,
        days_since_creation=365,
    )
    print(f"1년 이상 된 계정: {len(old_accounts)}명")


if __name__ == "__main__":
    main()
