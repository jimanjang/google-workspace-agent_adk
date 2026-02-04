# User Agent Specification

Google Workspace 유저 관리를 위한 에이전트 시스템 명세서

---

## 📋 개요

이 시스템은 Google Workspace Admin SDK를 활용하여 유저 조회, 필터링, 드라이브 파일 권한 관리를 수행하는 멀티 에이전트 시스템입니다.

---

## 🏗️ 에이전트 구조

```
root_agent (라우터)
├── fetch_agent (유저 조회 에이전트)
└── drive_permission_agent (파일 권한 삭제 에이전트)
```

---

## 1️⃣ Root Agent

### 역할

사용자 요청을 분석하여 적절한 하위 에이전트로 라우팅합니다.

### Description

```
Google Workspace 관리 작업을 위한 라우터 에이전트.
유저 조회 요청은 fetch_agent로, 드라이브 권한 관리는 drive_permission_agent로 전달합니다.
```

### Instruction

```
너는 Google Workspace 관리 요청을 적절한 에이전트로 라우팅하는 역할을 해.

**라우팅 규칙:**
- 유저 조회/검색 관련 → fetch_agent
- 드라이브 파일 권한 삭제 관련 → drive_permission_agent

**필수 사전 정보:**
모든 작업 시작 전, 사용자에게 다음 정보를 요청해:
- admin_email: 관리자 이메일
- domain: Google Workspace 도메인
```

### Sub Agents

- `fetch_agent`
- `drive_permission_agent`

---

## 2️⃣ Fetch Agent (유저 조회 에이전트)

### 역할

Google Admin SDK를 사용하여 유저를 조회하고, 다양한 필터 조건으로 검색합니다.

### Description

```
Google Workspace 유저 조회 전문 에이전트.
사용자의 자연어 요청을 분석하여 적절한 쿼리를 생성하고 유저 목록을 조회합니다.
```

### Instruction

```
너는 Google Workspace 유저 조회 전문 에이전트야.
사용자의 요청을 분석하여 build_query 도구로 쿼리를 생성하고, fetch_users 도구로 조회해.

**지원하는 필터 필드:**
- isAdmin: 관리자 여부 (boolean)
- isSuspended: 정지 여부 (boolean)
- isArchived: 아카이브 여부 (boolean)
- isDelegatedAdmin: 위임 관리자 여부 (boolean)
- orgUnitPath: 조직 단위 경로 (string)
- email: 이메일 (prefix 검색 가능)
- name: 이름 (검색)

**예시 요청 → 쿼리 변환:**
- "아카이브된 사용자 보여줘" → isArchived=True
- "정지된 관리자 목록" → isSuspended=True isAdmin=True
- "Sales 팀 유저" → orgUnitPath=/Sales
```

### Tools

#### 🛠️ build_query

사용자의 필터 조건을 Google Admin SDK 쿼리 문자열로 변환합니다.

```python
def build_query(
    # 기본 필드
    is_admin: bool = None,
    is_suspended: bool = None,
    is_archived: bool = None,
    is_delegated_admin: bool = None,
    org_unit_path: str = None,
    email_prefix: str = None,
    name: str = None,
    # 보안 필드 (API 쿼리 가능)
    is_enrolled_2sv: bool = None,
    is_enforced_2sv: bool = None,
    # 관계 필드
    manager: str = None,
    direct_manager: str = None,
    # 복합 필드 (콜론 구문)
    org_title: str = None,           # organizations:title
    org_department: str = None,      # organizations:department
    external_employee_id: str = None, # externalIds:employee_id
    # 커스텀 스키마 (딕셔너리 형태)
    custom_schema: dict = None,      # {"스키마명.필드명": "값"}
) -> str:
    """
    필터 조건을 Admin SDK 쿼리 문자열로 변환합니다.

    Args:
        is_admin: 관리자 여부 필터
        is_suspended: 정지 여부 필터
        is_archived: 아카이브 여부 필터
        is_delegated_admin: 위임 관리자 여부 필터
        org_unit_path: 조직 단위 경로 (예: /Sales, /Engineering)
        email_prefix: 이메일 prefix 검색 (예: john → john*)
        name: 이름 검색
        is_enrolled_2sv: 2단계 인증 등록 여부
        is_enforced_2sv: 2단계 인증 강제 여부
        org_title: 직위/직책
        org_department: 부서
        external_employee_id: 사번/직원 ID
        custom_schema: 커스텀 스키마 {"스키마명.필드명": "값"}

    Returns:
        str: Google Admin SDK 쿼리 문자열
             예: "isArchived=true isAdmin=true"

    Examples:
        >>> build_query(is_archived=True)
        "isArchived=true"

        >>> build_query(is_admin=True, is_enrolled_2sv=False)
        "isAdmin=true isEnrolledIn2Sv=false"

        >>> build_query(org_title="Manager")
        "organizations:title:Manager"

        >>> build_query(external_employee_id="E00123")
        "externalIds:employee_id:E00123"

        >>> build_query(custom_schema={"CustomInfo.Level": "5"})
        "customSchemas.CustomInfo.Level=5"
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

    # 문자열 필드
    if org_unit_path:
        query_parts.append(f"orgUnitPath={org_unit_path}")
    if email_prefix:
        query_parts.append(f"email:{email_prefix}*")
    if name:
        query_parts.append(f"name='{name}'")

    # 조직 정보 (콜론 구문)
    if org_title:
        query_parts.append(f"organizations:title:{org_title}")
    if org_department:
        query_parts.append(f"organizations:department:{org_department}")

    # 외부 ID
    if external_employee_id:
        query_parts.append(f"externalIds:employee_id:{external_employee_id}")

    # 커스텀 스키마
    if custom_schema:
        for key, value in custom_schema.items():
            query_parts.append(f"customSchemas.{key}={value}")

    return " ".join(query_parts)
```

#### 🛠️ fetch_users

생성된 쿼리로 유저를 조회합니다.

```python
def fetch_users(
    admin_email: str,
    domain: str,
    query: str = None,
    max_results: int = 100,
    projection: str = "full"
) -> list[dict]:
    """
    Google Workspace 유저 목록을 조회합니다.

    Args:
        admin_email: 위임 관리자 이메일
        domain: Google Workspace 도메인
        query: build_query로 생성된 쿼리 문자열
        max_results: 최대 결과 수
        projection: 조회 상세도 (basic, full)

    Returns:
        list[dict]: 유저 객체 리스트
    """
    service = build_admin_client(admin_email)

    users = []
    page_token = None

    while True:
        response = service.users().list(
            domain=domain,
            query=query,
            pageToken=page_token,
            maxResults=min(max_results, 500),
            projection=projection,
        ).execute()

        users.extend(response.get("users", []))

        page_token = response.get("nextPageToken")
        if not page_token or len(users) >= max_results:
            break

    return users[:max_results]
```

#### 🛠️ filter_users_post_fetch

API 레벨에서 쿼리할 수 없는 필드(`lastLoginTime`, `creationTime`)를 Python에서 후처리 필터링합니다.

> ⚠️ **참고**: `isEnrolledIn2Sv`, `isEnforcedIn2Sv`는 API 쿼리가 가능하므로 `build_query`에서 처리합니다.

```python
from datetime import datetime, timedelta
from typing import Optional

def filter_users_post_fetch(
    users: list[dict],
    last_login_before: str = None,      # ISO 날짜 (예: "2024-01-01")
    last_login_after: str = None,
    created_before: str = None,
    created_after: str = None,
    days_since_last_login: int = None,  # N일 이상 미로그인
    days_since_creation: int = None,    # N일 이상 경과된 계정
) -> list[dict]:
    """
    API 조회 후 추가 필터링을 수행합니다.

    ⚠️ 이 함수는 lastLoginTime, creationTime 필드만 필터링합니다.
    isEnrolledIn2Sv, isEnforcedIn2Sv는 API 쿼리로 필터링하세요.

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

        >>> # 2024년 이전 생성 계정
        >>> filter_users_post_fetch(users, created_before="2024-01-01")

        >>> # 1년 이상 된 계정 중 30일 미로그인
        >>> filter_users_post_fetch(users,
        ...     days_since_creation=365,
        ...     days_since_last_login=30)
    """
    filtered = users.copy()

    def parse_datetime(dt_str: str) -> Optional[datetime]:
        """Google API datetime 문자열 파싱"""
        if not dt_str:
            return None
        try:
            # Google API 형식: "2024-01-15T09:30:00.000Z"
            return datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
        except:
            return None

    def parse_date(date_str: str) -> Optional[datetime]:
        """날짜 문자열 파싱 (YYYY-MM-DD)"""
        if not date_str:
            return None
        try:
            return datetime.strptime(date_str, "%Y-%m-%d")
        except:
            return None

    now = datetime.now()

    # 1) lastLoginTime 필터
    if last_login_before:
        threshold = parse_date(last_login_before)
        if threshold:
            filtered = [
                u for u in filtered
                if (dt := parse_datetime(u.get("lastLoginTime"))) and dt < threshold
            ]

    if last_login_after:
        threshold = parse_date(last_login_after)
        if threshold:
            filtered = [
                u for u in filtered
                if (dt := parse_datetime(u.get("lastLoginTime"))) and dt > threshold
            ]

    # 2) days_since_last_login 필터 (N일 이상 미로그인)
    if days_since_last_login is not None:
        threshold = now - timedelta(days=days_since_last_login)
        filtered = [
            u for u in filtered
            if (dt := parse_datetime(u.get("lastLoginTime"))) is None  # 로그인 기록 없음
            or dt < threshold  # 오래된 로그인
        ]

    # 3) creationTime 필터
    if created_before:
        threshold = parse_date(created_before)
        if threshold:
            filtered = [
                u for u in filtered
                if (dt := parse_datetime(u.get("creationTime"))) and dt < threshold
            ]

    if created_after:
        threshold = parse_date(created_after)
        if threshold:
            filtered = [
                u for u in filtered
                if (dt := parse_datetime(u.get("creationTime"))) and dt > threshold
            ]

    # 4) days_since_creation 필터 (N일 이상 전에 생성된 계정)
    if days_since_creation is not None:
        threshold = now - timedelta(days=days_since_creation)
        filtered = [
            u for u in filtered
            if (dt := parse_datetime(u.get("creationTime"))) and dt < threshold
        ]

    return filtered
```

### 🔀 2단계 필터링 전략

```
[사용자 요청]
    ↓
[1단계] API 쿼리 필터링 (build_query + fetch_users)
    - isAdmin, isSuspended, isArchived
    - isEnrolledIn2Sv, isEnforcedIn2Sv ← API 쿼리 가능!
    - organizations, externalIds, customSchemas
    - manager, directManager 등
    ↓
[2단계] Python 후처리 필터링 (filter_users_post_fetch)
    - lastLoginTime (N일 이상 미로그인)
    - creationTime (특정 날짜 이전/이후 생성)
    ↓
[최종 결과]
```

### 📋 사용 예시 매핑

| 요청                                 | 1단계: build_query                               | 2단계: filter_users_post_fetch |
| ------------------------------------ | ------------------------------------------------ | ------------------------------ |
| "90일 이상 미로그인 유저"            | (전체 조회)                                      | `days_since_last_login=90`     |
| "정지된 유저 중 2단계 인증 미등록"   | `isSuspended=true isEnrolledIn2Sv=false`         | (불필요)                       |
| "2024년 이전 생성된 아카이브 유저"   | `isArchived=true`                                | `created_before="2024-01-01"`  |
| "관리자 중 6개월 미로그인"           | `isAdmin=true`                                   | `days_since_last_login=180`    |
| "2단계 인증 미등록 관리자"           | `isAdmin=true isEnrolledIn2Sv=false`             | (불필요)                       |
| "직위가 Manager인 아카이브 유저"     | `isArchived=true organizations:title:Manager`    | (불필요)                       |
| "사번이 E001로 시작하는 정지된 유저" | `isSuspended=true externalIds:employee_id:E001*` | (불필요)                       |

### ⚠️ 주의사항

1. **성능**: 후처리 필터는 먼저 **API 쿼리로 최대한 범위를 좁힌 후** 적용해야 효율적
2. **페이지네이션**: 후처리 필터가 있으면 `max_results`를 크게 잡고 전체 조회 필요
3. **None 처리**: `lastLoginTime`이 없는 유저 (한 번도 로그인 안 함) 케이스 고려
4. **2SV 필드**: `isEnrolledIn2Sv`, `isEnforcedIn2Sv`는 **API 쿼리 가능** - 후처리 불필요!

---

## 3️⃣ Drive Permission Agent (파일 권한 삭제 에이전트)

### 역할

유저의 드라이브 파일 권한을 조회하고 삭제합니다.

### Description

```
Google Drive 파일 권한 관리 전문 에이전트.
특정 유저들의 드라이브 파일을 조회하고 권한을 삭제합니다.
```

### Instruction

```
너는 Google Drive 파일 권한 관리 전문 에이전트야.

**프로세스:**
1. 유저 이메일 목록을 받아 각 유저의 드라이브 파일 조회
2. 파일 목록과 권한 정보를 사용자에게 출력
3. 사용자 확인 후 권한 삭제 진행
4. 삭제 결과 리포트 출력

**주의사항:**
- 권한 삭제 전 반드시 사용자 확인을 받을 것
- 삭제할 파일과 권한 목록을 명확히 보여줄 것
```

### Tools

#### 🛠️ fetch_user_drive_files

유저의 드라이브 파일 목록을 조회합니다. (기존 구현 사용)

#### 🛠️ remove_permission

파일의 특정 권한을 삭제합니다. (기존 구현 사용)

#### 🛠️ save_users_to_csv

유저 목록을 CSV 파일로 저장합니다. (기존 구현 사용)

---

## 📊 유저 JSON 스키마 참조

> 📖 **상세 쿼리 문법은 `knowledge_base.md` 참조**

### ✅ API 쿼리 가능 필드

| 필드명             | 타입    | 쿼리 구문                      | 설명                         |
| ------------------ | ------- | ------------------------------ | ---------------------------- |
| `primaryEmail`     | string  | `email:prefix*`                | 기본 이메일                  |
| `name`             | object  | `name='이름'`                  | 이름 (givenName, familyName) |
| `isAdmin`          | boolean | `isAdmin=true/false`           | 관리자 여부                  |
| `isDelegatedAdmin` | boolean | `isDelegatedAdmin=true/false`  | 위임 관리자 여부             |
| `isSuspended`      | boolean | `isSuspended=true/false`       | 정지 여부                    |
| `isArchived`       | boolean | `isArchived=true/false`        | 아카이브 여부                |
| `orgUnitPath`      | string  | `orgUnitPath=/Path`            | 조직 단위 경로               |
| `isEnrolledIn2Sv`  | boolean | `isEnrolledIn2Sv=true/false`   | 2단계 인증 등록 여부 ✅      |
| `isEnforcedIn2Sv`  | boolean | `isEnforcedIn2Sv=true/false`   | 2단계 인증 강제 여부 ✅      |
| `organizations`    | object  | `organizations:값`             | 직위, 부서 등                |
| `externalIds`      | object  | `externalIds:값`               | 사번, 외부 ID                |
| `customSchemas`    | object  | `customSchemas.스키마.필드:값` | 커스텀 스키마 필드           |

### ❌ 후처리 필요 필드 (API 쿼리 불가)

| 필드명          | 타입   | 후처리 방법                      | 설명               |
| --------------- | ------ | -------------------------------- | ------------------ |
| `lastLoginTime` | string | `days_since_last_login` 파라미터 | 마지막 로그인 시간 |
| `creationTime`  | string | `created_before/after` 파라미터  | 계정 생성 시간     |
| `id`            | string | (쿼리 불가)                      | 유저 고유 ID       |
| `password`      | string | **절대 쿼리 불가**               | 비밀번호           |
| `recoveryEmail` | string | (쿼리 불가)                      | 복구 이메일        |
| `recoveryPhone` | string | (쿼리 불가)                      | 복구 전화번호      |

---

## 📁 파일 구조

```
user-agent/
├── app/
│   ├── agent.py          # 에이전트 정의
│   ├── fetch_user.py     # 유저 조회 Tool 함수들
│   ├── drive_utils.py    # 드라이브 관련 Tool 함수들
│   ├── csv_utils.py      # CSV 유틸리티
│   └── main.py           # 엔트리포인트
└── USER_SPEC.md          # 이 문서
```

---

## 🔄 다음 구현 단계

1. [ ] `build_query` 함수 구현 (`fetch_user.py`)
2. [ ] `fetch_users` 함수 리팩토링 (쿼리 파라미터 지원)
3. [ ] `fetch_agent` instruction 및 tools 설정
4. [ ] `drive_permission_agent` 분리 구현
5. [ ] `root_agent` 라우팅 로직 설정
6. [ ] 테스트 및 검증
