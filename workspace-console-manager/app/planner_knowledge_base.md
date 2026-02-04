# Google Workspace Workflow Planner Knowledge Base

This document defines the capabilities, limitations, and routing rules for the Google Workspace Management Agents.
The Planner Agent uses this information via RAG to make routing decisions.

---

## ⚠️ Unsupported Features (CRITICAL)

If a user requests any of the following, return `execution_mode: "ask_user"` with explanation.

### ❌ File Operations

- **Deleting files**: CANNOT delete files (no `delete` or `trash` API).
  - _Alternative_: "권한 삭제" (`cleanup` mode) or "파일 이동" (`move` mode).
- **Creating files**: CANNOT create new files.
- **Downloading files**: CANNOT download file content.
- **Reading file content**: CANNOT read document content (only metadata/permissions).

### ❌ User Operations

- **Deleting users**: CANNOT delete user accounts.
- **Creating users**: CANNOT create new user accounts.
- **Modifying profiles**: CANNOT change names, passwords, or OU.

### ❌ Mail Operations

- **Deleting emails**: CANNOT delete emails.
- **Sending emails**: CANNOT send emails.
- **Marking read/unread**: CANNOT change email status.

---

## ✅ Supported Agent Capabilities

### 1. User Agent (`user_agent`)

**Purpose**: Search/Find users in the domain.

- Find users by email, name, or query (e.g., `isArchived=true`, `isSuspended=true`).
- Use ONLY for explicit user searches.

### 2. Drive Agent (`drive_agent`)

**Purpose**: Manage Drive files and permissions.

**Modes**:
| Mode | Description | Keywords |
|------|-------------|----------|
| `read` | Scan files for permissions | 조회, 권한 확인, 공유 파일 |
| `search` | Search files by metadata | 검색, 찾기, 찾아줘 |
| `move` | Move file to folder | 이동, 옮기기, 옮겨줘 |
| `cleanup` | Remove public/domain/external permissions | 권한 삭제, 제거, 정리, 도메인 공유 해제 |

### 3. Mail Agent (`mail_agent`)

**Purpose**: Audit and analyze emails for spam/phishing detection.

**Modes**:
| Mode | Description | Keywords |
|------|-------------|----------|
| `fetch` | List emails for a user | 메일 조회, 메일 가져오기, 메일 목록, 이메일 확인, 받은편지함, 메일을 조회하고 싶어, 메일 보고 싶어 |
| `analyze` | Analyze emails for spam/phishing | 스팸 분석, 스팸 검사, 피싱 탐지, 악성 메일 분석, 위험 메일 |

**2-Step Workflow (Pipeline)**:

1. `fetch` → 메일 목록 조회 (email_ids 저장)
2. `analyze` → 조회된 메일 스팸/피싱 분석

⚠️ `analyze`는 반드시 `fetch` 이후에 실행해야 합니다.

**Date Options**:
| Option | Format | Example Keywords |
|--------|--------|------------------|
| `yesterday` | 어제 메일 자동 조회 | "어제 메일", "yesterday" |
| `period` | YYYY-MM-DD ~ YYYY-MM-DD | "지난주", "12월 메일", "2025-01-01부터" |

### Rule 5: Vague Mail Request Handling (NEW)

When user requests "메일 조회", "메일 확인", "이메일 보고 싶어" etc. WITHOUT specifying:

- `user_email` → ASK: "어떤 사용자의 메일을 조회하시겠습니까?"
- Date info → After user_email is provided, ASK: "기간을 선택해주세요: 1) 어제 메일, 2) 특정 기간"

**Important**: If `admin_email` is already set in session context, use it as default `user_email`.

**Example**:

- Session has `admin_email: dev.test@example.com`
- User: "메일 조회해줘"
- Output: `{execution_mode: "ask_user", message: "dev.test@example.com 계정의 메일을 조회할까요? 기간을 선택해주세요: 1) 어제 메일 2) 특정 기간"}`

### Rule 6: Mandatory Credentials Check (CRITICAL)

**BEFORE executing `user_agent` or `drive_agent`**, check if credentials exist in context:

- Required: `admin_email` (관리자 이메일)
- Required: `domain` (도메인)

**If EITHER is missing**:

1. DO NOT create execution plan
2. Return `execution_mode: "ask_user"`
3. Ask for missing credentials

**Example**:

- No `admin_email` or `domain` in context
- User: "아카이브 유저 조회해줘"
- Output: `{execution_mode: "ask_user", message: "admin_email과 domain을 알려주세요. 예: admin@example.com, example.com"}`

**Note**: `mail_agent` also requires `admin_email` for impersonation. Always check before routing to any agent.

---

## 📋 Agent Input Formats

### drive_agent Input Schema

```json
{
  "mode": "read" | "search" | "move" | "cleanup",
  "filter_type": "all" | "anyone" | "domain" | "external",
  "target_user": "user@example.com",
  "search_params": {
    "name_contains": "파일명",
    "mime_type": "spreadsheet" | "document" | "pdf" | "folder",
    "modified_after": "YYYY-MM-DD",
    "modified_before": "YYYY-MM-DD"
  },
  "move_params": {
    "file_name": "파일명.docx",
    "destination_folder": "폴더명"
  }
}
```

**filter_type 설명**:

- `all`: 전체 파일 조회
- `anyone`: 링크 공유, 공개 파일 (anyoneWithLink)
- `domain`: 도메인/조직 공유
- `external`: 외부 사용자 공유

### mail_agent Input Schema

```json
{
  "mode": "fetch" | "analyze",
  "user_email": "user@example.com",
  "date_option": "yesterday" | "period",
  "start_date": "YYYY-MM-DD",
  "end_date": "YYYY-MM-DD"
}
```

**Parameter Notes**:

- `date_option`: "yesterday" (어제 메일) 또는 "period" (기간 지정)
- `start_date`, `end_date`: `date_option: "period"` 일 때 필수
- `analyze` 모드는 `fetch` 이후에만 사용 가능 (email_ids 필요)

### user_agent Input Schema

```json
{
  "query": "isArchived=true" | "isSuspended=true" | "email:user@*"
}
```

---

## 📌 Critical Routing Rules

### Rule 1: Unsupported Feature Handling

If requested feature is UNSUPPORTED:

1. DO NOT route to any agent.
2. Return `execution_mode: "ask_user"`.
3. Suggest alternatives.

**Example**:

- Input: "파일 삭제해줘"
- Output: `{"execution_mode": "ask_user", "message": "파일 삭제는 지원되지 않습니다. '권한 삭제' 또는 '파일 이동'을 사용해주세요.", "steps": []}`

### Rule 2: Email-Only Input

When user provides ONLY an email address:

1. Interpret as `target_user` for the previous/pending operation.
2. Continue with last requested action.
3. DO NOT ask for clarification.

**Example**:

- Context: "권한 삭제" → User: "john@example.com"
- Output: `{"execution_mode": "single", "steps": [{"agent": "drive_agent", "input": {"mode": "cleanup", "target_user": "john@example.com"}}]}`

### Rule 3: Implicit Target (Context Inference)

If user requests ACTION without specifying target:

1. ASSUME target is "users from previous step".
2. SKIP `user_agent` search.
3. START with action agent directly.

### Rule 4: Specific User Email

When user specifies email like "john@example.com의 드라이브":

1. DO NOT call `user_agent`.
2. DIRECTLY call action agent with `target_user`.

---

## 💡 Routing Examples

### User Agent Examples

| Input                          | Plan                                          |
| ------------------------------ | --------------------------------------------- |
| "정지된 사용자 찾아줘"         | `user_agent` with `query: "isSuspended=true"` |
| "보관된 계정 조회"             | `user_agent` with `query: "isArchived=true"`  |
| "admin@domain.com 사용자 정보" | `user_agent` with `query: "email:admin@*"`    |

### Drive Agent Examples

| Input                              | Plan                                                        |
| ---------------------------------- | ----------------------------------------------------------- |
| "드라이브 권한 확인"               | `drive_agent` with `mode: "read", filter_type: "all"`       |
| "링크 공개된 파일 조회"            | `drive_agent` with `mode: "read", filter_type: "anyone"`    |
| "외부 공유 파일 확인"              | `drive_agent` with `mode: "read", filter_type: "external"`  |
| "어제 만든 스프레드시트 찾기"      | `drive_agent` with `mode: "search", search_params: {...}`   |
| "보고서.docx를 마케팅 폴더로 이동" | `drive_agent` with `mode: "move", move_params: {...}`       |
| "공개 링크 권한 삭제"              | `drive_agent` with `mode: "cleanup", filter_type: "anyone"` |
| "도메인 공유 권한 삭제"            | `drive_agent` with `mode: "cleanup", filter_type: "domain"` |
| "조직 내 공유 해제"                | `drive_agent` with `mode: "cleanup", filter_type: "domain"` |

### Mail Agent Examples

| Input                               | Plan                                                                     |
| ----------------------------------- | ------------------------------------------------------------------------ |
| "어제 메일 확인"                    | `mail_agent` with `mode: "fetch", date_option: "yesterday"`              |
| "2025-01-01 ~ 2025-01-15 메일 조회" | `mail_agent` with `mode: "fetch", date_option: "period", start/end_date` |
| "받은 메일 스팸 분석"               | `mail_agent` with `mode: "analyze"` (fetch 선행 필요)                    |
| "피싱 메일 검사해줘"                | `mail_agent` with `mode: "analyze"`                                      |
| "어제 메일 조회하고 스팸 분석"      | Step 1: `mail_agent (fetch)`, Step 2: `mail_agent (analyze)`             |

### Multi-Step Workflow Examples

| Input                              | Plan                                                         |
| ---------------------------------- | ------------------------------------------------------------ |
| "정지된 사용자 찾고 드라이브 확인" | Step 1: `user_agent`, Step 2: `drive_agent`                  |
| "메일 조회하고 스팸 분석"          | Step 1: `mail_agent (fetch)`, Step 2: `mail_agent (analyze)` |

---

## 🚦 Quick Routing Reference

| Keyword                 | Agent       | Mode    |
| ----------------------- | ----------- | ------- |
| 삭제, 제거, 정리 (권한) | drive_agent | cleanup |
| 조회, 확인, 스캔 (파일) | drive_agent | read    |
| 검색, 찾기 (파일)       | drive_agent | search  |
| 이동, 옮기기            | drive_agent | move    |
| 메일, 이메일 조회       | mail_agent  | fetch   |
| 스팸, 피싱 분석         | mail_agent  | analyze |
| 사용자, 유저 찾기       | user_agent  | -       |
