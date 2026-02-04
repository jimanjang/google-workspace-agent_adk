from googleapiclient.errors import HttpError
from googleapiclient.discovery import build
from google.oauth2 import service_account
import os, dotenv, re
import logging
from app.utils.logging_config import setup_logging, log_context

dotenv.load_dotenv()

setup_logging()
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


def build_admin_client(admin_email: str):
    """Admin SDK 클라이언트 생성"""
    _validate_service_account_file()
    credentials = service_account.Credentials.from_service_account_file(
        SERVICE_ACCOUNT_FILE, scopes=SCOPES
    ).with_subject(admin_email)

    return build("admin", "directory_v1", credentials=credentials)


from typing import Optional


def fetch_users(
    admin_email: str,
    domain: str,
    query: Optional[str] = None,
) -> list[dict]:
    logger.info(
        "Running fetch_users %s",
        log_context(admin_email=admin_email, domain=domain, query=query),
    )

    """
    쿼리를 기반으로 유저를 조회합니다.
    
    Args:
        admin_email: 관리자 이메일
        domain: 도메인
        query: Admin SDK 쿼리 문자열 (RAG가 생성한 값)
    """
    service = build_admin_client(admin_email)  # 클라이언트 빌드 함수 가정

    try:
        # API 호출 파라미터 구성
        list_params = {
            "domain": domain,
            "maxResults": 100,
            "projection": "full",
        }

        if query:
            # orgUnitPath는 따옴표 없이 사용해야 함
            # RAG가 orgUnitPath='/경로' 형태로 생성할 수 있으므로 정리
            query = re.sub(r"orgUnitPath=['\"]([^'\"]+)['\"]", r"orgUnitPath=\1", query)

            list_params["query"] = query
            # orgUnitPath는 viewType=admin_view 필수
            # 참고: https://developers.google.com/workspace/admin/directory/v1/guides/search-users#fields
            if "orgUnitPath" in query:
                list_params["viewType"] = "admin_view"

        results = service.users().list(**list_params).execute()

        users = results.get("users", [])
        logger.info(
            "Fetched users from Admin SDK %s",
            log_context(
                admin_email=admin_email, domain=domain, query=query, count=len(users)
            ),
        )
        return users  # 필요한 필드만 정제해서 리턴하면 더 좋음
    except HttpError as e:
        status_code = e.resp.status
        reason = getattr(e, "reason", str(e))

        logger.error(
            "Admin SDK error while fetching users %s",
            log_context(
                admin_email=admin_email,
                domain=domain,
                query=query,
                status_code=status_code,
                reason=reason,
            ),
            exc_info=True,
        )

        # 에러 유형별 상세 처리
        if status_code == 400:
            # 쿼리 문법 오류 - 사용자에게 명확한 피드백 제공
            return {
                "status": "error",
                "code": "INVALID_QUERY",
                "message": f"쿼리 문법 오류가 발생했습니다: {reason}",
                "query": query,
            }
        elif status_code in (401, 403):
            # 인증/권한 오류
            return {
                "status": "error",
                "code": "AUTH_ERROR",
                "message": f"인증 오류가 발생했습니다. 관리자 권한을 확인해주세요. ({reason})",
            }
        elif status_code == 429:
            # Rate limit - backoff decorator가 처리하도록 재발생
            raise
        elif 500 <= status_code < 600:
            # 서버 오류 - 재시도 가능하도록 재발생
            raise
        else:
            # 기타 오류
            return {
                "status": "error",
                "code": "API_ERROR",
                "message": f"API 오류가 발생했습니다 ({status_code}): {reason}",
            }


# ---------------------------------------------------
# Query Builder
# ---------------------------------------------------


def build_query(
    # 기본 필드
    is_admin: bool = None,
    is_suspended: bool = None,
    is_archived: bool = None,
    is_delegated_admin: bool = None,
    org_unit_path: str = None,
    email_prefix: str = None,
    email: str = None,
    name: str = None,
    given_name: str = None,
    family_name: str = None,
    # 보안 필드 (API 쿼리 가능)
    is_enrolled_2sv: bool = None,
    is_enforced_2sv: bool = None,
    # 조직 정보 필드
    org_title: str = None,
    org_department: str = None,
    org_name: str = None,
    org_description: str = None,
    org_cost_center: str = None,
    # 외부 ID (type과 value 모두 지정 가능)
    external_id_type: str = None,  # 예: "organization", "employee_id"
    external_id_value: str = None,
    # 커스텀 스키마 (딕셔너리 형태)
    custom_schema: dict = None,
    # 관계 필드
    manager: str = None,
    manager_id: str = None,
    direct_manager: str = None,
    direct_manager_id: str = None,
    # 연락처 필드
    im: str = None,
    phone: str = None,
    # 주소 필드
    address: str = None,
    address_po_box: str = None,
    address_extended: str = None,
    address_street: str = None,
    address_locality: str = None,
    address_region: str = None,
    address_postal_code: str = None,
    address_country: str = None,
) -> str:
    """
    필터 조건을 Admin SDK 쿼리 문자열로 변환합니다.

    Args:
        is_admin: 슈퍼 관리자 여부 필터
        is_suspended: 계정 정지 여부 필터
        is_archived: 아카이브 여부 필터
        is_delegated_admin: 위임 관리자 여부 필터
        org_unit_path: 조직 단위 경로 (예: /Sales, /Engineering)
        email_prefix: 이메일 prefix 검색 (예: john → john*)
        email: 이메일 정확히 일치 검색
        name: 이름 검색 (givenName과 familyName 결합값)
        given_name: 이름(first name) 검색 (prefix 검색 지원: 값 끝에 * 추가)
        family_name: 성(last name) 검색 (prefix 검색 지원: 값 끝에 * 추가)
        is_enrolled_2sv: 2단계 인증 등록 여부
        is_enforced_2sv: 2단계 인증 강제 여부
        org_title: 직위/직책
        org_department: 부서
        org_name: 조직명
        org_description: 조직 설명
        org_cost_center: 비용 센터
        external_id_type: 외부 ID 타입 (예: "organization", "employee_id")
        external_id_value: 외부 ID 값
        custom_schema: 커스텀 스키마 {"스키마명.필드명": "값"}
        manager: 매니저 이메일 (직속 또는 상위 체인)
        manager_id: 매니저 ID (직속 또는 상위 체인)
        direct_manager: 직속 매니저 이메일
        direct_manager_id: 직속 매니저 ID
        im: IM 네트워크 ID
        phone: 전화번호
        address: 전체 주소 검색
        address_po_box: 사서함 번호
        address_extended: 확장 주소 (예: 동/호수)
        address_street: 도로명 주소
        address_locality: 시/군/구
        address_region: 시/도
        address_postal_code: 우편번호
        address_country: 국가

    Returns:
        str: Google Admin SDK 쿼리 문자열
             예: "isArchived=true isAdmin=true"

    Examples:
        >>> build_query(is_archived=True)
        'isArchived=true'

        >>> build_query(is_admin=True, is_enrolled_2sv=False)
        'isAdmin=true isEnrolledIn2Sv=false'

        >>> build_query(org_title="매니저")
        'orgTitle:매니저'

        >>> build_query(manager="boss@company.com")
        'manager=boss@company.com'

        >>> build_query(address_country="Korea")
        'addressCountry:Korea'
    """
    query_parts = []

    # 기본 Boolean 필드
    if is_admin is not None:
        query_parts.append(f"isAdmin={str(is_admin).lower()}")
    if is_suspended is not None:
        query_parts.append(f"isSuspended={str(is_suspended).lower()}")
    if is_archived is not None:
        query_parts.append(f"isArchived={str(is_archived).lower()}")
    if is_delegated_admin is not None:
        query_parts.append(f"isDelegatedAdmin={str(is_delegated_admin).lower()}")

    # 보안 필드
    if is_enrolled_2sv is not None:
        query_parts.append(f"isEnrolledIn2Sv={str(is_enrolled_2sv).lower()}")
    if is_enforced_2sv is not None:
        query_parts.append(f"isEnforcedIn2Sv={str(is_enforced_2sv).lower()}")

    # 문자열 필드 - 이름 관련
    if org_unit_path:
        # orgUnitPath는 따옴표 없이 사용해야 함 (예: orgUnitPath=/Sales)
        clean_path = org_unit_path.strip("'\"")
        query_parts.append(f"orgUnitPath={clean_path}")
    if email_prefix:
        query_parts.append(f"email:{email_prefix}*")
    if email:
        query_parts.append(f"email={email}")
    if name:
        query_parts.append(f"name:'{name}'")
    if given_name:
        # prefix 검색 지원: 값에 *가 없으면 콜론 구문, 있으면 그대로 사용
        if given_name.endswith("*"):
            query_parts.append(f"givenName:{given_name}")
        else:
            query_parts.append(f"givenName:{given_name}")
    if family_name:
        if family_name.endswith("*"):
            query_parts.append(f"familyName:{family_name}")
        else:
            query_parts.append(f"familyName:{family_name}")

    # 관계 필드 - 매니저
    if manager:
        query_parts.append(f"manager={manager}")
    if manager_id:
        query_parts.append(f"managerId={manager_id}")
    if direct_manager:
        query_parts.append(f"directManager={direct_manager}")
    if direct_manager_id:
        query_parts.append(f"directManagerId={direct_manager_id}")

    # 연락처 필드
    if im:
        query_parts.append(f"im:{im}")
    if phone:
        query_parts.append(f"phone={phone}")

    # 주소 필드
    if address:
        query_parts.append(f"address:{address}")
    if address_po_box:
        query_parts.append(f"addressPoBox:{address_po_box}")
    if address_extended:
        query_parts.append(f"addressExtended:{address_extended}")
    if address_street:
        query_parts.append(f"addressStreet:{address_street}")
    if address_locality:
        query_parts.append(f"addressLocality:{address_locality}")
    if address_region:
        query_parts.append(f"addressRegion:{address_region}")
    if address_postal_code:
        query_parts.append(f"addressPostalCode:{address_postal_code}")
    if address_country:
        query_parts.append(f"addressCountry:{address_country}")

    # 조직 정보
    if org_title:
        query_parts.append(f"orgTitle:{org_title}")
    if org_department:
        query_parts.append(f"orgDepartment:{org_department}")
    if org_name:
        query_parts.append(f"orgName:{org_name}")
    if org_description:
        query_parts.append(f"orgDescription:{org_description}")
    if org_cost_center:
        query_parts.append(f"orgCostCenter:{org_cost_center}")

    # 외부 ID - externalId:값 (type 무관하게 value로 검색)
    if external_id_value:
        query_parts.append(f"externalId:{external_id_value}")

    # 커스텀 스키마
    if custom_schema:
        for key, value in custom_schema.items():
            query_parts.append(f"{key}={value}")

    return " ".join(query_parts)


# ---------------------------------------------------
# Post-Fetch Filter
# ---------------------------------------------------

from datetime import datetime, timedelta


def filter_users_post_fetch(
    users: list[dict],
    # 날짜 필터 (API 쿼리 불가능 - 후처리 전용)
    last_login_before: Optional[str] = None,
    last_login_after: Optional[str] = None,
    created_before: Optional[str] = None,
    created_after: Optional[str] = None,
    days_since_last_login: Optional[int] = None,
    days_since_creation: Optional[int] = None,
) -> list[dict]:
    """
    API 조회 후 추가 필터링을 수행합니다.

    ⚠️ 이 함수는 API 쿼리로 필터링할 수 없는 날짜 기반 필드만 처리합니다:
    - lastLoginTime (마지막 로그인 시간)
    - creationTime (계정 생성 시간)

    💡 다음 필드들은 API 쿼리로 가능하므로 build_query()를 사용하세요:
    - manager, directManager → build_query(manager="email")
    - orgTitle, orgDepartment → build_query(org_title="title")
    - externalId → build_query(external_id_value="value")

    Args:
        users: fetch_users로 가져온 유저 목록
        last_login_before: 이 날짜 이전에 마지막 로그인한 유저 (YYYY-MM-DD)
        last_login_after: 이 날짜 이후에 마지막 로그인한 유저 (YYYY-MM-DD)
        created_before: 이 날짜 이전에 생성된 계정 (YYYY-MM-DD)
        created_after: 이 날짜 이후에 생성된 계정 (YYYY-MM-DD)
        days_since_last_login: N일 이상 로그인 안 한 유저
        days_since_creation: N일 이상 전에 생성된 계정

    Returns:
        list[dict]: 필터링된 유저 목록

    Examples:
        >>> # 90일 이상 미로그인 유저
        >>> filter_users_post_fetch(users, days_since_last_login=90)

        >>> # 2024년 1월 1일 이후 로그인한 유저
        >>> filter_users_post_fetch(users, last_login_after="2024-01-01")

        >>> # 2024년 1월 ~ 12월 사이에 로그인한 유저
        >>> filter_users_post_fetch(users, last_login_after="2024-01-01", last_login_before="2024-12-31")

        >>> # 1년 이상 된 계정
        >>> filter_users_post_fetch(users, days_since_creation=365)
    """
    filtered = users.copy()

    def parse_datetime(dt_str: str) -> Optional[datetime]:
        """Google API datetime 문자열 파싱"""
        if not dt_str:
            return None
        try:
            return datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
        except:
            return None

    def parse_date(date_str: str) -> Optional[datetime]:
        """날짜 문자열 파싱 (YYYY-MM-DD) - UTC timezone 포함"""
        if not date_str:
            return None
        try:
            from datetime import timezone

            # UTC timezone 추가하여 offset-aware datetime 반환
            return datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except:
            return None

    from datetime import timezone

    now = datetime.now(timezone.utc)  # UTC timezone으로 통일

    # 1) lastLoginTime 필터
    if last_login_before:
        threshold = parse_date(last_login_before)
        if threshold:
            filtered = [
                u
                for u in filtered
                if (dt := parse_datetime(u.get("lastLoginTime"))) and dt < threshold
            ]

    if last_login_after:
        threshold = parse_date(last_login_after)
        if threshold:
            filtered = [
                u
                for u in filtered
                if (dt := parse_datetime(u.get("lastLoginTime"))) and dt > threshold
            ]

    # 2) days_since_last_login 필터 (N일 이상 미로그인)
    if days_since_last_login is not None:
        threshold = now - timedelta(days=days_since_last_login)
        filtered = [
            u
            for u in filtered
            if (dt := parse_datetime(u.get("lastLoginTime"))) is None or dt < threshold
        ]

    # 3) creationTime 필터
    if created_before:
        threshold = parse_date(created_before)
        if threshold:
            filtered = [
                u
                for u in filtered
                if (dt := parse_datetime(u.get("creationTime"))) and dt < threshold
            ]

    if created_after:
        threshold = parse_date(created_after)
        if threshold:
            filtered = [
                u
                for u in filtered
                if (dt := parse_datetime(u.get("creationTime"))) and dt > threshold
            ]

    # 4) days_since_creation 필터
    if days_since_creation is not None:
        threshold = now - timedelta(days=days_since_creation)
        filtered = [
            u
            for u in filtered
            if (dt := parse_datetime(u.get("creationTime"))) and dt < threshold
        ]

    return filtered
