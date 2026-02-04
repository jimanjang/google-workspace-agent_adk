# Policy Dashboard Server

Chrome Policy API와 Cloud Identity API를 사용하여 Google Workspace 정책을 관리하는 대시보드 백엔드 서버입니다.

## 기능

### Chrome Policy API

- URL 차단/허용 리스트 조회 및 업데이트

### Cloud Identity API

- 2FA(2단계 인증) 강제 설정 조회 및 토글
- 사용자별 2FA 등록 상태 조회

## 설치

```bash
cd policy-dashboard-server
uv venv
uv sync
```

## 환경변수 설정

`.env.example`을 `.env`로 복사하고 값을 설정하세요:

```bash
cp .env.example .env
```

필수 환경변수:

- `SERVICE_ACCOUNT_FILE`: 서비스 계정 JSON 파일 경로
- `ADMIN_EMAIL`: 도메인 위임할 관리자 이메일
- `CUSTOMER_ID`: Google Workspace Customer ID

## 실행

```bash
uv run uvicorn app.main:app --host localhost --port 8091 --reload
```

## API 엔드포인트

| Method | Endpoint                         | Description            |
| ------ | -------------------------------- | ---------------------- |
| GET    | `/api/policy/chrome/url-block`   | URL 차단 설정 조회     |
| PATCH  | `/api/policy/chrome/url-block`   | URL 차단 설정 업데이트 |
| GET    | `/api/policy/identity/2fa`       | 2FA 설정 조회          |
| PATCH  | `/api/policy/identity/2fa`       | 2FA 토글               |
| GET    | `/api/policy/identity/2fa/users` | 사용자별 2FA 상태      |

## 필요한 API 권한

Google Cloud Console에서 다음 API를 활성화해야 합니다:

- Chrome Policy API
- Admin SDK API
- Cloud Identity API (선택)

서비스 계정에 Domain-Wide Delegation 권한이 필요합니다.
