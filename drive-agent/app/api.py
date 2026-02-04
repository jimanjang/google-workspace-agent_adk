from googleapiclient.discovery import build
import os
import logging
from google.oauth2 import service_account
import dotenv

# .env 로드
dotenv.load_dotenv()

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/admin.directory.user.readonly",
    "https://www.googleapis.com/auth/admin.directory.user",
    "https://www.googleapis.com/auth/drive",
]

SERVICE_ACCOUNT_FILE = os.getenv("SERVICE_ACCOUNT_FILE")
# user_email은 하드코딩 (나중에 수정 가능)
USER_EMAIL = "aron.kim@beta.netkillersoft.com"


def create_and_share_files():
    if not SERVICE_ACCOUNT_FILE or not os.path.exists(SERVICE_ACCOUNT_FILE):
        logger.error(f"SERVICE_ACCOUNT_FILE not found at {SERVICE_ACCOUNT_FILE}")
        return

    credentials = service_account.Credentials.from_service_account_file(
        SERVICE_ACCOUNT_FILE, scopes=SCOPES
    ).with_subject(USER_EMAIL)

    service = build("drive", "v3", credentials=credentials)

    logger.info(f"Starting file creation for {USER_EMAIL}...")

    # 도메인 추출 (domain 공유용)
    domain = USER_EMAIL.split("@")[-1]

    # 생성할 파일 정보들 (15개)
    # 5개: anyone, 5개: domain, 5개: 특정 사용자
    configs = []

    # 1. Anyone (Public)
    for i in range(1, 6):
        configs.append(
            {
                "name": f"[Public] {i:02d}_External_Shared_Report",
                "perm": {"type": "anyone", "role": "reader"},
            }
        )

    # 2. Domain
    for i in range(1, 6):
        configs.append(
            {
                "name": f"[Internal] {i:02d}_Department_Only_Doc",
                "perm": {"type": "domain", "role": "reader", "domain": domain},
            }
        )

    # 3. Specific User (dev.test@beta.netkillersoft.com)
    target_user = "dev.test@beta.netkillersoft.com"
    for i in range(1, 6):
        configs.append(
            {
                "name": f"[Secret] {i:02d}_Project_Review_for_Dev",
                "perm": {"type": "user", "role": "writer", "emailAddress": target_user},
            }
        )

    for config in configs:
        name = config["name"]
        perm = config["perm"]

        # 1. 파일 생성
        file_metadata = {
            "name": name,
            "mimeType": "application/vnd.google-apps.document",
        }

        try:
            file = service.files().create(body=file_metadata, fields="id").execute()
            file_id = file.get("id")
            logger.info(f"Created: {name} (ID: {file_id})")

            # 2. 권한 추가
            service.permissions().create(fileId=file_id, body=perm).execute()
            logger.info(
                f"Shared with: {perm.get('type')} ({perm.get('emailAddress') or perm.get('domain') or 'everyone'})"
            )

        except Exception as e:
            logger.error(f"Error creating/sharing {name}: {e}")


if __name__ == "__main__":
    create_and_share_files()
