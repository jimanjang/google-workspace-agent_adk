# app/monitor_tools.py
"""
Drive Activity Monitor Tools

Google Drive Changes API를 통해 변경 사항을 추적하고
Redis에 활동 이력을 저장하는 모듈입니다.
"""
import json
import logging
import os
from datetime import datetime
from typing import Optional, Any

import dotenv
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from app.backoff import retry_on_api_error
from app.session_manager import get_redis_client, WORKFLOW_TTL

dotenv.load_dotenv()
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/drive",
]

SERVICE_ACCOUNT_FILE = os.getenv("SERVICE_ACCOUNT_FILE")

# Redis 키 패턴
ACTIVITIES_KEY_PREFIX = "drive:activities:"
PAGE_TOKEN_KEY_PREFIX = "drive:page_token:"
ALERTS_KEY_PREFIX = "drive:alerts:"
STATS_KEY_PREFIX = "drive:stats:"


def _validate_service_account_file():
    """SERVICE_ACCOUNT_FILE 환경 변수 검증"""
    if not SERVICE_ACCOUNT_FILE:
        raise EnvironmentError(
            "SERVICE_ACCOUNT_FILE environment variable is not set. "
            "Please set it to the path of your service account JSON file."
        )
    if not os.path.exists(SERVICE_ACCOUNT_FILE):
        raise FileNotFoundError(
            f"Service account file not found at: {SERVICE_ACCOUNT_FILE}. "
            "Please check the file path."
        )
    return True


def _build_drive_client(user_email: str):
    """사용자를 대신하여 Drive API 클라이언트를 생성합니다."""
    _validate_service_account_file()
    credentials = service_account.Credentials.from_service_account_file(
        SERVICE_ACCOUNT_FILE, scopes=SCOPES
    ).with_subject(user_email)
    return build("drive", "v3", credentials=credentials)


# =============================================================================
# Changes API Functions
# =============================================================================


@retry_on_api_error
def get_start_page_token(user_email: str) -> str:
    """
    현재 시점의 Changes API 시작 토큰을 가져옵니다.

    이 토큰은 이후 변경 사항 조회의 기준점이 됩니다.
    """
    logger.info(f"🔑 Getting start page token for user: {user_email}")

    try:
        drive = _build_drive_client(user_email)
        response = drive.changes().getStartPageToken(supportsAllDrives=True).execute()

        token = response.get("startPageToken")
        logger.info(f"✅ Start page token: {token}")
        return token

    except Exception as e:
        logger.error(f"❌ Error getting start page token: {e}")
        return None


@retry_on_api_error
def get_changes(user_email: str, page_token: str, page_size: int = 100) -> dict:
    """
    page_token 이후의 모든 변경 사항을 가져옵니다.

    Args:
        user_email: 사용자 이메일
        page_token: 조회 시작 토큰
        page_size: 페이지당 결과 수 (max 1000)

    Returns:
        {
            "changes": [...],  # 변경 이력 리스트
            "next_page_token": str,  # 다음 페이지 토큰 (더 있으면)
            "new_start_page_token": str  # 새 시작 토큰 (다 가져왔으면)
        }
    """
    logger.info(f"📋 Getting changes for user: {user_email}, token: {page_token}")

    try:
        drive = _build_drive_client(user_email)

        response = (
            drive.changes()
            .list(
                pageToken=page_token,
                pageSize=page_size,
                includeItemsFromAllDrives=True,
                supportsAllDrives=True,
                fields="nextPageToken, newStartPageToken, changes(changeType, time, removed, fileId, file(id, name, mimeType, modifiedTime, owners, permissions, sharingUser, shared))",
            )
            .execute()
        )

        changes = response.get("changes", [])
        next_page_token = response.get("nextPageToken")
        new_start_page_token = response.get("newStartPageToken")

        logger.info(f"✅ Found {len(changes)} changes")

        return {
            "changes": changes,
            "next_page_token": next_page_token,
            "new_start_page_token": new_start_page_token,
        }

    except Exception as e:
        logger.error(f"❌ Error getting changes: {e}")
        return {
            "changes": [],
            "next_page_token": None,
            "new_start_page_token": None,
            "error": str(e),
        }


def get_all_changes_since_token(
    user_email: str, page_token: str, max_pages: int = 10
) -> dict:
    """
    특정 토큰 이후의 모든 변경 사항을 페이지네이션하며 가져옵니다.

    Args:
        user_email: 사용자 이메일
        page_token: 시작 토큰
        max_pages: 최대 페이지 수 (무한 루프 방지)

    Returns:
        모든 변경 사항과 새 시작 토큰
    """
    all_changes = []
    current_token = page_token
    pages_fetched = 0

    while current_token and pages_fetched < max_pages:
        result = get_changes(user_email, current_token)

        if "error" in result:
            return {"changes": all_changes, "error": result["error"]}

        all_changes.extend(result["changes"])
        pages_fetched += 1

        if result["new_start_page_token"]:
            # 모든 변경 사항을 가져왔음
            return {
                "changes": all_changes,
                "new_start_page_token": result["new_start_page_token"],
                "total_changes": len(all_changes),
            }

        current_token = result["next_page_token"]

    return {
        "changes": all_changes,
        "next_page_token": current_token,
        "total_changes": len(all_changes),
        "pages_fetched": pages_fetched,
    }


# =============================================================================
# Activity Storage Functions
# =============================================================================


def save_activities(user_email: str, changes: list[dict]) -> bool:
    """
    변경 이력을 Redis에 저장합니다.
    각 활동은 개별적으로 저장되어 시간순 조회가 가능합니다.
    """
    client = get_redis_client()
    if not client:
        logger.error("❌ Redis client unavailable")
        return False

    try:
        # 활동을 처리하여 저장
        for change in changes:
            file_info = change.get("file", {})
            if not file_info:
                continue

            activity = {
                "change_type": change.get("changeType", "unknown"),
                "time": change.get("time"),
                "removed": change.get("removed", False),
                "file_id": change.get("fileId"),
                "file_name": file_info.get("name"),
                "mime_type": file_info.get("mimeType"),
                "modified_time": file_info.get("modifiedTime"),
                "shared": file_info.get("shared", False),
                "user_email": user_email,
                "saved_at": datetime.utcnow().isoformat(),
            }

            # 소유자 정보 추출
            owners = file_info.get("owners", [])
            if owners:
                activity["owner_email"] = owners[0].get("emailAddress")

            # 쉐어링 사용자 정보
            sharing_user = file_info.get("sharingUser", {})
            if sharing_user:
                activity["sharing_user_email"] = sharing_user.get("emailAddress")

            # 외부 공유 감지 (경고 생성 대상)
            permissions = file_info.get("permissions", [])
            is_public = any(p.get("type") == "anyone" for p in permissions)
            activity["is_public"] = is_public

            # Redis에 저장 (List로 최근 활동 유지)
            key = f"{ACTIVITIES_KEY_PREFIX}{user_email}"
            client.lpush(key, json.dumps(activity, ensure_ascii=False))
            client.expire(key, WORKFLOW_TTL * 24)  # 24시간 유지

            # 외부 공유인 경우 경고 생성
            if is_public:
                save_alert(user_email, activity)

        logger.info(f"✅ Saved {len(changes)} activities for {user_email}")
        return True

    except Exception as e:
        logger.error(f"❌ Error saving activities: {e}")
        return False


def get_activities(user_email: str, limit: int = 50, offset: int = 0) -> list[dict]:
    """
    저장된 활동 이력을 조회합니다.
    """
    client = get_redis_client()
    if not client:
        return []

    try:
        key = f"{ACTIVITIES_KEY_PREFIX}{user_email}"
        # Redis LRANGE는 start와 end가 inclusive
        activities_raw = client.lrange(key, offset, offset + limit - 1)

        activities = [json.loads(a) for a in activities_raw]
        logger.info(f"📋 Retrieved {len(activities)} activities for {user_email}")
        return activities

    except Exception as e:
        logger.error(f"❌ Error getting activities: {e}")
        return []


# =============================================================================
# Alerts Functions
# =============================================================================


def save_alert(user_email: str, activity: dict) -> bool:
    """
    보안 경고를 Redis에 저장합니다.
    """
    client = get_redis_client()
    if not client:
        return False

    try:
        alert = {
            "type": "public_share_detected",
            "severity": "warning",
            "file_id": activity.get("file_id"),
            "file_name": activity.get("file_name"),
            "detected_at": datetime.utcnow().isoformat(),
            "activity_time": activity.get("time"),
            "message": f"File '{activity.get('file_name')}' was shared publicly",
        }

        key = f"{ALERTS_KEY_PREFIX}{user_email}"
        client.lpush(key, json.dumps(alert, ensure_ascii=False))
        client.expire(key, WORKFLOW_TTL * 24 * 7)  # 7일 유지

        logger.warning(f"⚠️ Alert created: {alert['message']}")
        return True

    except Exception as e:
        logger.error(f"❌ Error saving alert: {e}")
        return False


def get_alerts(user_email: str, limit: int = 20) -> list[dict]:
    """
    보안 경고를 조회합니다.
    """
    client = get_redis_client()
    if not client:
        return []

    try:
        key = f"{ALERTS_KEY_PREFIX}{user_email}"
        alerts_raw = client.lrange(key, 0, limit - 1)

        alerts = [json.loads(a) for a in alerts_raw]
        logger.info(f"⚠️ Retrieved {len(alerts)} alerts for {user_email}")
        return alerts

    except Exception as e:
        logger.error(f"❌ Error getting alerts: {e}")
        return []


# =============================================================================
# Stats Functions
# =============================================================================


def calculate_stats(user_email: str) -> dict:
    """
    활동 통계를 계산합니다.
    """
    activities = get_activities(user_email, limit=500)

    if not activities:
        return {
            "total_activities": 0,
            "file_type_distribution": {},
            "activities_by_day": {},
            "public_files_count": 0,
        }

    # 파일 타입별 분포
    file_type_counts = {}
    public_files = set()
    activities_by_day = {}

    for activity in activities:
        mime_type = activity.get("mime_type", "unknown")

        # MIME 타입을 읽기 쉬운 형태로 변환
        type_name = _mime_to_readable(mime_type)
        file_type_counts[type_name] = file_type_counts.get(type_name, 0) + 1

        # 공개 파일 수집
        if activity.get("is_public"):
            public_files.add(activity.get("file_id"))

        # 날짜별 활동 수
        time_str = activity.get("time", "")
        if time_str:
            date_str = time_str[:10]  # YYYY-MM-DD
            activities_by_day[date_str] = activities_by_day.get(date_str, 0) + 1

    return {
        "total_activities": len(activities),
        "file_type_distribution": file_type_counts,
        "activities_by_day": activities_by_day,
        "public_files_count": len(public_files),
    }


def _mime_to_readable(mime_type: str) -> str:
    """MIME 타입을 읽기 쉬운 이름으로 변환"""
    mime_map = {
        "application/vnd.google-apps.document": "Google Docs",
        "application/vnd.google-apps.spreadsheet": "Google Sheets",
        "application/vnd.google-apps.presentation": "Google Slides",
        "application/vnd.google-apps.folder": "Folders",
        "application/pdf": "PDF",
        "image/jpeg": "Images",
        "image/png": "Images",
        "video/mp4": "Videos",
        "application/zip": "Archives",
    }

    for key, value in mime_map.items():
        if mime_type.startswith(key):
            return value

    if mime_type.startswith("image/"):
        return "Images"
    if mime_type.startswith("video/"):
        return "Videos"
    if mime_type.startswith("audio/"):
        return "Audio"

    return "Other"


# =============================================================================
# Page Token Management
# =============================================================================


def save_page_token(user_email: str, token: str) -> bool:
    """페이지 토큰을 Redis에 저장합니다."""
    client = get_redis_client()
    if not client:
        return False

    try:
        key = f"{PAGE_TOKEN_KEY_PREFIX}{user_email}"
        client.set(key, token)
        client.expire(key, WORKFLOW_TTL * 24 * 30)  # 30일 유지
        logger.info(f"✅ Saved page token for {user_email}")
        return True
    except Exception as e:
        logger.error(f"❌ Error saving page token: {e}")
        return False


def get_page_token(user_email: str) -> Optional[str]:
    """저장된 페이지 토큰을 조회합니다."""
    client = get_redis_client()
    if not client:
        return None

    try:
        key = f"{PAGE_TOKEN_KEY_PREFIX}{user_email}"
        token = client.get(key)
        return token
    except Exception as e:
        logger.error(f"❌ Error getting page token: {e}")
        return None


# =============================================================================
# Sync Function (combines all)
# =============================================================================


def sync_drive_changes(user_email: str) -> dict:
    """
    드라이브 변경 사항을 동기화합니다.

    1. 저장된 페이지 토큰이 있으면 그 이후의 변경 사항을 가져옴
    2. 없으면 현재 시점의 토큰을 저장 (최초 동기화)
    3. 변경 사항을 활동 이력으로 저장
    4. 새 토큰을 저장
    """
    logger.info(f"🔄 Starting sync for user: {user_email}")

    # 저장된 토큰 확인
    saved_token = get_page_token(user_email)

    if not saved_token:
        # 최초 동기화: 현재 시점의 토큰만 저장
        logger.info("   First sync - getting initial token")
        new_token = get_start_page_token(user_email)
        if new_token:
            save_page_token(user_email, new_token)
            return {
                "status": "initialized",
                "message": "Initial sync completed. Changes will be tracked from now on.",
                "page_token": new_token,
            }
        else:
            return {
                "status": "error",
                "message": "Failed to get initial page token",
            }

    # 변경 사항 가져오기
    result = get_all_changes_since_token(user_email, saved_token)

    if "error" in result:
        return {
            "status": "error",
            "message": result["error"],
        }

    changes = result.get("changes", [])
    new_token = result.get("new_start_page_token") or result.get("next_page_token")

    # 활동 이력 저장
    if changes:
        save_activities(user_email, changes)

    # 새 토큰 저장
    if new_token:
        save_page_token(user_email, new_token)

    return {
        "status": "success",
        "changes_synced": len(changes),
        "new_page_token": new_token,
    }
