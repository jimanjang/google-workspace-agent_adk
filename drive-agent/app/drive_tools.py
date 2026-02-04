import logging
import os
from concurrent.futures import ThreadPoolExecutor, as_completed

import dotenv
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from app.backoff import retry_on_api_error

dotenv.load_dotenv()
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/admin.directory.user.readonly",
    "https://www.googleapis.com/auth/admin.directory.user",
    "https://www.googleapis.com/auth/drive",
]

SERVICE_ACCOUNT_FILE = os.getenv("SERVICE_ACCOUNT_FILE")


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


def build_drive_client_impersonate(user_email: str):
    _validate_service_account_file()
    credentials = service_account.Credentials.from_service_account_file(
        SERVICE_ACCOUNT_FILE, scopes=SCOPES
    ).with_subject(user_email)

    return build("drive", "v3", credentials=credentials)


@retry_on_api_error
def fetch_user_drive_files(admin_email: str, user_email: str) -> list[dict]:
    """
    Fetches all files for a specific user where they are an owner.
    Returns file metadata including permissions.

    Includes automatic retry with exponential backoff for 429/5xx errors.
    """
    logger.info(f"📂 Fetching files for user: {user_email}")
    try:
        drive = build_drive_client_impersonate(user_email)
        files = []
        page_token = None

        while True:
            res = (
                drive.files()
                .list(
                    q=f"'{user_email}' in owners",
                    fields=(
                        "nextPageToken, " "files(id, name, permissions(id, role, type))"
                    ),
                    pageToken=page_token,
                    includeItemsFromAllDrives=True,
                    supportsAllDrives=True,
                    corpora="allDrives",
                )
                .execute()
            )

            files.extend(res.get("files", []))
            page_token = res.get("nextPageToken")
            if not page_token:
                break

        logger.info(f"✅ Found {len(files)} files for {user_email}")
        return files
    except Exception as e:
        logger.error(f"❌ Error fetching files for {user_email}: {e}")
        return []


def filter_files_by_permission_type(
    files: list[dict], filter_type: str = "all"
) -> list[dict]:
    """
    Filters files based on permission type.

    Args:
        files: A list of file dictionaries. Each dictionary should have:
            - id: The file ID
            - name: The file name
            - permissions: A list of permission objects with 'id', 'role', and 'type' fields
        filter_type: The type of permission filter to apply. One of:
            - "all": Return ALL files without any permission filtering
            - "anyone": Files shared with anyone who has the link (anyoneWithLink)
            - "domain": Files shared with the domain/organization
            - "external": Files shared externally (anyone OR users outside organization)

    Returns:
        A list of files matching the filter criteria.
        Returns an empty list if no matching files are found.

    Example:
        >>> files = [{"id": "123", "name": "doc.txt", "permissions": [{"type": "anyone", "role": "reader"}]}]
        >>> filter_files_by_permission_type(files, "anyone")
        [{"id": "123", "name": "doc.txt", "permissions": [{"type": "anyone", "role": "reader"}]}]
    """
    # Validate input
    if not files:
        return []

    if not isinstance(files, list):
        logger.warning(
            f"filter_files_by_permission_type received non-list input: {type(files)}"
        )
        return []

    valid_filter_types = ["all", "anyone", "domain", "external"]
    if filter_type not in valid_filter_types:
        logger.warning(f"Invalid filter_type '{filter_type}', defaulting to 'anyone'")
        filter_type = "anyone"

    logger.info(f"🔍 Filtering files with filter_type='{filter_type}'")

    # filter_type == 'all': Return ALL files without any filtering
    if filter_type == "all":
        logger.info(f"✅ Returning all {len(files)} files (no permission filtering)")
        return files

    filtered_files = []
    for file in files:
        if "permissions" not in file:
            continue

        matches_filter = False
        matching_permissions = []

        for perm in file["permissions"]:
            perm_type = perm.get("type", "")

            if filter_type == "anyone":
                # Only anyoneWithLink (public sharing)
                if perm_type == "anyone":
                    matches_filter = True
                    matching_permissions.append(perm)

            elif filter_type == "domain":
                # Domain-wide sharing
                if perm_type == "domain":
                    matches_filter = True
                    matching_permissions.append(perm)

            elif filter_type == "external":
                # External sharing: anyone OR external users
                if perm_type == "anyone":
                    matches_filter = True
                    matching_permissions.append(perm)
                # Note: For external user detection, would need to compare email domains
                # This is a simplified implementation

        if matches_filter:
            # Include the file with info about which permissions matched
            file_result = {
                **file,
                "matched_filter": filter_type,
                "matching_permissions": matching_permissions,
            }
            filtered_files.append(file_result)

    logger.info(
        f"✅ Found {len(filtered_files)} files matching filter_type='{filter_type}'"
    )
    return filtered_files


# Backward compatibility alias
def get_files_with_public_permissions(files: list[dict]) -> list[dict]:
    """Deprecated: Use filter_files_by_permission_type instead."""
    return filter_files_by_permission_type(files, filter_type="anyone")


@retry_on_api_error
def remove_permission(user_email: str, file_id: str, permission_id: str) -> bool:
    """
    Removes a specific permission from a file.

    Includes automatic retry with exponential backoff for 429/5xx errors.
    """
    logger.info(
        f"🗑️ Removing permission {permission_id} from file {file_id} ({user_email})"
    )
    try:
        drive = build_drive_client_impersonate(user_email)
        drive.permissions().delete(fileId=file_id, permissionId=permission_id).execute()

        logger.info(f"✅ Permission removed: {permission_id}")
        return True
    except HttpError as e:
        logger.error(
            f"❌ Failed to remove permission {permission_id} from {file_id}: {e}"
        )
        return False


@retry_on_api_error
def remove_permissions_by_type(
    user_email: str, files: list[dict], permission_type: str = "anyone"
) -> dict:
    """
    Scans the provided files and removes permissions of the specified type.
    Returns a summary of actions taken.

    Args:
        user_email: Owner email for impersonation
        files: List of file dicts with permissions
        permission_type: Type of permission to remove
            - "anyone": Public link sharing (anyoneWithLink)
            - "domain": Domain-wide sharing
            - "all": Remove all non-owner permissions
    """
    logger.info(
        f"🛡️ Starting permissions cleanup for {user_email} (type: {permission_type})"
    )

    removed_count = 0
    errors_count = 0
    processed_files = []

    for file in files:
        file_id = file.get("id")
        file_name = file.get("name")
        permissions = file.get("permissions", [])

        file_action = {
            "file_name": file_name,
            "file_id": file_id,
            "removed_permissions": [],
        }

        for perm in permissions:
            perm_type = perm.get("type", "")
            perm_role = perm.get("role", "")
            perm_id = perm.get("id", "")

            # Determine if this permission should be removed
            should_remove = False

            if permission_type == "anyone":
                should_remove = perm_type == "anyone"
            elif permission_type == "domain":
                should_remove = perm_type == "domain"
            elif permission_type == "all":
                # Remove all except owner
                should_remove = perm_role != "owner"

            if should_remove:
                success = remove_permission(user_email, file_id, perm_id)

                if success:
                    removed_count += 1
                    file_action["removed_permissions"].append(
                        {"id": perm_id, "type": perm_type}
                    )
                else:
                    errors_count += 1

        if file_action["removed_permissions"]:
            processed_files.append(file_action)

    return {
        "status": "completed",
        "user_email": user_email,
        "permission_type_filter": permission_type,
        "total_files_scanned": len(files),
        "files_with_permissions_removed": len(processed_files),
        "total_permissions_removed": removed_count,
        "errors": errors_count,
        "details": processed_files,
    }


def remove_single_file_permissions(
    user_email: str,
    file_name: str,
    file_id: str = None,
    permission_type: str = "anyone",
) -> dict:
    """
    특정 파일의 권한만 삭제합니다.

    파일명으로 검색하거나, file_id가 주어지면 직접 해당 파일의 권한을 삭제합니다.

    Args:
        user_email: 파일 소유자 이메일
        file_name: 삭제할 파일 이름 (file_id 없을 경우 검색용)
        file_id: 파일 ID (있으면 직접 사용, 없으면 file_name으로 검색)
        permission_type: 삭제할 권한 타입 ("anyone", "domain", "all")

    Returns:
        삭제 결과 딕셔너리
    """
    logger.info(
        f"🎯 [SINGLE FILE] Removing '{permission_type}' permissions from file: {file_name}"
    )
    logger.info(f"   User: {user_email}")

    try:
        drive = build_drive_client_impersonate(user_email)

        # file_id가 없으면 file_name으로 검색
        if not file_id:
            logger.info(f"   Searching for file by name: {file_name}")

            # 검색 쿼리 구성 (부분 일치 지원)
            q = f"name contains '{file_name}' and trashed = false"

            res = (
                drive.files()
                .list(
                    q=q,
                    fields="files(id, name, permissions(id, role, type, emailAddress))",
                    includeItemsFromAllDrives=True,
                    supportsAllDrives=True,
                    corpora="allDrives",
                )
                .execute()
            )

            files = res.get("files", [])

            if not files:
                logger.warning(f"   ⚠️ No files found matching: {file_name}")
                return {
                    "status": "not_found",
                    "mode": "single_file_cleanup",
                    "user_email": user_email,
                    "file_name": file_name,
                    "message": f"'{file_name}' 이름을 포함하는 파일을 찾을 수 없습니다.",
                    "permissions_removed": 0,
                }

            # 정확한 이름 매칭 우선, 없으면 첫 번째 결과 사용
            target_file = None
            for f in files:
                if f.get("name") == file_name:
                    target_file = f
                    break

            if not target_file:
                # 정확한 매칭 없으면 첫 번째 결과 사용
                target_file = files[0]
                logger.info(f"   Using closest match: {target_file.get('name')}")

            file_id = target_file.get("id")
            actual_file_name = target_file.get("name")
            permissions = target_file.get("permissions", [])

        else:
            # file_id가 있으면 직접 조회
            logger.info(f"   Using provided file_id: {file_id}")

            file_info = (
                drive.files()
                .get(
                    fileId=file_id,
                    fields="id, name, permissions(id, role, type, emailAddress)",
                    supportsAllDrives=True,
                )
                .execute()
            )

            actual_file_name = file_info.get("name", file_name)
            permissions = file_info.get("permissions", [])

        logger.info(f"   Found file: {actual_file_name} (ID: {file_id})")
        logger.info(f"   Total permissions: {len(permissions)}")

        # 권한 필터링 및 삭제
        removed_count = 0
        errors_count = 0
        removed_permissions = []

        for perm in permissions:
            perm_type = perm.get("type", "")
            perm_id = perm.get("id", "")

            # 삭제 대상 판별
            should_remove = False

            if permission_type == "all":
                # owner 권한은 삭제 불가, 나머지 모두 삭제
                if perm.get("role") != "owner":
                    should_remove = True
            elif permission_type == "anyone":
                if perm_type == "anyone":
                    should_remove = True
            elif permission_type == "domain":
                if perm_type == "domain":
                    should_remove = True

            if should_remove:
                success = remove_permission(user_email, file_id, perm_id)
                if success:
                    removed_count += 1
                    removed_permissions.append(
                        {
                            "permission_id": perm_id,
                            "type": perm_type,
                            "role": perm.get("role"),
                        }
                    )
                else:
                    errors_count += 1

        logger.info(f"✅ [SINGLE FILE] Completed: {removed_count} permissions removed")

        return {
            "status": "success" if removed_count > 0 else "no_matching_permissions",
            "mode": "single_file_cleanup",
            "user_email": user_email,
            "file_id": file_id,
            "file_name": actual_file_name,
            "permission_type_filter": permission_type,
            "permissions_removed": removed_count,
            "errors": errors_count,
            "removed_permissions": removed_permissions,
            "message": (
                f"'{actual_file_name}' 파일에서 {removed_count}개의 권한을 삭제했습니다."
                if removed_count > 0
                else f"'{actual_file_name}' 파일에 삭제할 '{permission_type}' 권한이 없습니다."
            ),
        }

    except HttpError as e:
        logger.error(f"❌ [SINGLE FILE] HTTP Error: {e}")
        return {
            "status": "error",
            "mode": "single_file_cleanup",
            "user_email": user_email,
            "file_name": file_name,
            "error": str(e),
            "message": f"파일 권한 삭제 중 오류가 발생했습니다: {e}",
        }
    except Exception as e:
        logger.error(f"❌ [SINGLE FILE] Unexpected Error: {e}")
        return {
            "status": "error",
            "mode": "single_file_cleanup",
            "user_email": user_email,
            "file_name": file_name,
            "error": str(e),
            "message": f"예상치 못한 오류가 발생했습니다: {e}",
        }


def _cleanup_single_user(
    admin_email: str, user_email: str, permission_type: str = "anyone"
) -> dict:
    """
    Process permission cleanup for a single user.
    Helper function for parallel batch processing.

    Args:
        admin_email: Admin email for impersonation
        user_email: Target user's email
        permission_type: Type of permission to remove ("anyone", "domain", "all")
    """
    try:
        # Fetch files for this user
        files = fetch_user_drive_files(admin_email, user_email)

        if not files:
            return {
                "user_email": user_email,
                "status": "no_files",
                "permission_type": permission_type,
                "files_scanned": 0,
                "permissions_removed": 0,
                "errors": 0,
            }

        # Filter files by permission type
        filtered_files = filter_files_by_permission_type(
            files, filter_type=permission_type
        )

        if not filtered_files:
            return {
                "user_email": user_email,
                "status": f"no_{permission_type}_permissions",
                "permission_type": permission_type,
                "files_scanned": len(files),
                "permissions_removed": 0,
                "errors": 0,
            }

        # Remove permissions of the specified type
        cleanup_result = remove_permissions_by_type(
            user_email, filtered_files, permission_type=permission_type
        )

        return {
            "user_email": user_email,
            "status": cleanup_result.get("status", "completed"),
            "permission_type": permission_type,
            "files_scanned": cleanup_result.get("total_files_scanned", 0),
            "permissions_removed": cleanup_result.get("total_permissions_removed", 0),
            "errors": cleanup_result.get("errors", 0),
        }

    except Exception as e:
        logger.error(f"❌ Error processing {user_email}: {e}")
        return {
            "user_email": user_email,
            "status": "error",
            "permission_type": permission_type,
            "error_message": str(e),
            "files_scanned": 0,
            "permissions_removed": 0,
            "errors": 1,
        }


def batch_cleanup_permissions(
    admin_email: str,
    user_emails: list[str],
    permission_type: str = "anyone",
    max_workers: int = 5,
) -> dict:
    """
    Batch process permission cleanup for multiple users using parallel processing.
    Used in multi-agent workflows where user_agent provides a list of users.

    Args:
        admin_email: Admin email for impersonation
        user_emails: List of user emails to process
        permission_type: Type of permission to remove ("anyone", "domain", "all")
        max_workers: Maximum number of parallel workers (default: 5 to avoid API rate limits)

    Returns:
        Aggregated results for all users
    """
    logger.info(f"🔄 Starting PARALLEL batch cleanup for {len(user_emails)} users")
    logger.info(f"   Admin: {admin_email}")
    logger.info(f"   Permission type: {permission_type}")
    logger.info(f"   Max workers: {max_workers}")

    results = []
    total_permissions_removed = 0
    total_errors = 0

    # Use ThreadPoolExecutor for parallel processing
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        # Submit all tasks with permission_type
        future_to_user = {
            executor.submit(
                _cleanup_single_user, admin_email, user_email, permission_type
            ): user_email
            for user_email in user_emails
        }

        # Collect results as they complete
        for idx, future in enumerate(as_completed(future_to_user), 1):
            user_email = future_to_user[future]
            logger.info(f"📂 [{idx}/{len(user_emails)}] Completed: {user_email}")

            try:
                result = future.result()
                results.append(result)

                total_permissions_removed += result.get("permissions_removed", 0)
                total_errors += result.get("errors", 0)

            except Exception as e:
                logger.error(f"❌ Future failed for {user_email}: {e}")
                results.append(
                    {
                        "user_email": user_email,
                        "status": "error",
                        "permission_type": permission_type,
                        "error_message": str(e),
                        "files_scanned": 0,
                        "permissions_removed": 0,
                        "errors": 1,
                    }
                )
                total_errors += 1

    summary = {
        "status": "batch_completed",
        "processing_mode": "parallel",
        "permission_type_filter": permission_type,
        "max_workers": max_workers,
        "total_users_processed": len(user_emails),
        "total_permissions_removed": total_permissions_removed,
        "total_errors": total_errors,
        "per_user_results": results,
    }

    logger.info(f"✅ Parallel batch cleanup completed:")
    logger.info(f"   - Users processed: {len(user_emails)}")
    logger.info(f"   - Permission type: {permission_type}")
    logger.info(f"   - Total permissions removed: {total_permissions_removed}")
    logger.info(f"   - Total errors: {total_errors}")

    return summary


# =============================================================================
# Smart Searcher Functions
# =============================================================================


@retry_on_api_error
def search_files(
    user_email: str,
    query: str = None,
    name_contains: str = None,
    mime_type: str = None,
    modified_after: str = None,
    modified_before: str = None,
    in_folder: str = None,
    fields: str = "id, name, mimeType, modifiedTime, owners, parents",
) -> list[dict]:
    """
    복합 조건으로 드라이브 파일을 검색합니다.

    Args:
        user_email: 검색 대상 사용자 이메일
        query: 직접 q 파라미터 지정 (고급 사용자용, 다른 조건 무시)
        name_contains: 파일명 포함 문자열
        mime_type: MIME 타입 필터
            - 'spreadsheet': Google Sheets
            - 'document': Google Docs
            - 'presentation': Google Slides
            - 'pdf': PDF files
            - 'folder': 폴더만
            - 또는 전체 MIME 타입 직접 지정
        modified_after: 이 날짜 이후 수정된 파일 (ISO 8601: 2024-01-01 또는 2024-01-01T00:00:00)
        modified_before: 이 날짜 이전 수정된 파일
        in_folder: 특정 폴더 ID 내 검색
        fields: 반환할 필드 목록

    Returns:
        검색 결과 파일 리스트
    """
    logger.info(f"🔍 Searching files for user: {user_email}")

    # MIME 타입 단축어 매핑
    mime_type_map = {
        "spreadsheet": "application/vnd.google-apps.spreadsheet",
        "document": "application/vnd.google-apps.document",
        "presentation": "application/vnd.google-apps.presentation",
        "pdf": "application/pdf",
        "folder": "application/vnd.google-apps.folder",
        "image": "image/",
        "video": "video/",
    }

    try:
        drive = build_drive_client_impersonate(user_email)

        # q 파라미터 동적 생성
        if query:
            # 직접 쿼리가 주어지면 그대로 사용
            q = query
        else:
            # 조건들을 조합하여 쿼리 생성
            conditions = []

            if name_contains:
                conditions.append(f"name contains '{name_contains}'")

            if mime_type:
                # 단축어가 있으면 변환
                resolved_mime = mime_type_map.get(mime_type, mime_type)
                if resolved_mime.endswith("/"):
                    # 이미지/, 비디오/ 같은 접두사 매칭
                    conditions.append(f"mimeType contains '{resolved_mime}'")
                else:
                    conditions.append(f"mimeType = '{resolved_mime}'")

            if modified_after:
                conditions.append(f"modifiedTime > '{modified_after}'")

            if modified_before:
                conditions.append(f"modifiedTime < '{modified_before}'")

            if in_folder:
                conditions.append(f"'{in_folder}' in parents")

            # trashed 파일 제외
            conditions.append("trashed = false")

            q = " and ".join(conditions) if conditions else None

        logger.info(f"   Query: {q}")

        files = []
        page_token = None

        while True:
            request_params = {
                "fields": f"nextPageToken, files({fields})",
                "pageToken": page_token,
                "includeItemsFromAllDrives": True,
                "supportsAllDrives": True,
                "corpora": "allDrives",
            }
            if q:
                request_params["q"] = q

            res = drive.files().list(**request_params).execute()

            files.extend(res.get("files", []))
            page_token = res.get("nextPageToken")
            if not page_token:
                break

        logger.info(f"✅ Found {len(files)} files matching query")
        return files

    except Exception as e:
        logger.error(f"❌ Error searching files for {user_email}: {e}")
        return []


# =============================================================================
# File Mover Functions
# =============================================================================


@retry_on_api_error
def find_folder_by_name(user_email: str, folder_name: str) -> list[dict]:
    """
    폴더명으로 폴더를 검색합니다.

    Args:
        user_email: 검색 대상 사용자 이메일
        folder_name: 검색할 폴더명

    Returns:
        매칭되는 폴더 리스트 (id, name, parents 포함)
        여러 폴더가 같은 이름을 가질 수 있으므로 리스트 반환
    """
    logger.info(f"📁 Finding folder '{folder_name}' for user: {user_email}")

    try:
        drive = build_drive_client_impersonate(user_email)

        q = f"name = '{folder_name}' and mimeType = 'application/vnd.google-apps.folder' and trashed = false"

        res = (
            drive.files()
            .list(
                q=q,
                fields="files(id, name, parents)",
                includeItemsFromAllDrives=True,
                supportsAllDrives=True,
                corpora="allDrives",
            )
            .execute()
        )

        folders = res.get("files", [])
        logger.info(f"✅ Found {len(folders)} folders named '{folder_name}'")
        return folders

    except Exception as e:
        logger.error(f"❌ Error finding folder '{folder_name}': {e}")
        return []


@retry_on_api_error
def move_file(user_email: str, file_id: str, destination_folder_id: str) -> dict:
    """
    파일을 대상 폴더로 이동합니다.
    addParents/removeParents를 동시 사용하여 원자적 이동을 보장합니다.

    Args:
        user_email: 파일 소유자 이메일
        file_id: 이동할 파일 ID
        destination_folder_id: 대상 폴더 ID

    Returns:
        이동 결과 딕셔너리
    """
    logger.info(
        f"📦 Moving file {file_id} to folder {destination_folder_id} for user: {user_email}"
    )

    try:
        drive = build_drive_client_impersonate(user_email)

        # 현재 파일 정보 조회 (기존 부모 폴더 확인)
        file_info = (
            drive.files()
            .get(fileId=file_id, fields="id, name, parents", supportsAllDrives=True)
            .execute()
        )

        current_parents = file_info.get("parents", [])
        file_name = file_info.get("name", "Unknown")

        logger.info(f"   File: {file_name}")
        logger.info(f"   Current parents: {current_parents}")

        # 원자적 이동: addParents와 removeParents 동시 사용
        previous_parents = ",".join(current_parents)

        updated_file = (
            drive.files()
            .update(
                fileId=file_id,
                addParents=destination_folder_id,
                removeParents=previous_parents,
                fields="id, name, parents",
                supportsAllDrives=True,
            )
            .execute()
        )

        new_parents = updated_file.get("parents", [])
        logger.info(f"✅ File moved successfully. New parents: {new_parents}")

        return {
            "status": "success",
            "file_id": file_id,
            "file_name": file_name,
            "previous_parents": current_parents,
            "new_parents": new_parents,
            "destination_folder_id": destination_folder_id,
        }

    except HttpError as e:
        status_code = getattr(e.resp, "status", None) if hasattr(e, "resp") else None
        logger.error(f"❌ Error moving file {file_id}: {e}")
        return {
            "status": "error",
            "file_id": file_id,
            "error": f"파일 이동 중 오류가 발생했습니다. (Error: {status_code})",
        }
    except Exception as e:
        logger.error(f"❌ Unexpected error moving file {file_id}: {e}")
        return {
            "status": "error",
            "file_id": file_id,
            "error": "예상치 못한 오류가 발생했습니다.",
        }
