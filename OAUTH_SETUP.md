# OAuth 설정 가이드

## 개요

React 클라이언트에서 Google OAuth 인증을 사용하기 위한 설정 가이드입니다.

## 1. GCP OAuth 설정

### 1.1 OAuth 동의 화면 구성

1. [GCP Console](https://console.cloud.google.com/)에 접속
2. **APIs & Services** > **OAuth consent screen** 선택
3. 필요한 정보 입력 및 저장

### 1.2 OAuth 2.0 클라이언트 ID 생성

1. **APIs & Services** > **Credentials** 선택
2. **+ CREATE CREDENTIALS** > **OAuth client ID** 선택
3. Application type: **Web application** 선택
4. Name: 원하는 이름 입력 (예: Workspace Console Manager)
5. **Authorized redirect URIs** 섹션에 다음 URL 추가:
   - 로컬 개발: `http://localhost:8000/auth/callback`
   - 프로덕션: `https://your-backend-domain.com/auth/callback`
6. **CREATE** 클릭
7. Client ID와 Client Secret을 안전하게 저장

## 2. 백엔드 환경 변수 설정

`workspace-console-manager/app/.env` 파일에 다음 내용 추가:

```env
# Google OAuth Credentials
GOOGLE_CLIENT_ID=your-client-id.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=your-client-secret

# Backend URL (used in OAuth flow)
APP_URL=http://127.0.0.1:8000

# Frontend URL (redirect after OAuth)
CLIENT_URL=http://localhost:5173

# Session Security
SESSION_SECRET_KEY=generate-a-random-secret-key-here

# CORS Configuration
ALLOWED_ORIGINS=http://localhost:5173,http://localhost:3000,http://127.0.0.1:5173,http://127.0.0.1:3000

# Google API Settings
GOOGLE_API_KEY=your-google-api-key
GOOGLE_CLOUD_PROJECT=your-project-id
GOOGLE_CLOUD_LOCATION=us-central1
```

### 세션 키 생성 방법

터미널에서 다음 명령어 실행:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

출력된 값을 `SESSION_SECRET_KEY`에 사용하세요.

## 3. 프론트엔드 환경 변수 설정

`client/.env` 파일 생성 (`.env.example` 참고):

```env
# Backend API URL
VITE_AGENT_URL=http://localhost:8000
```

## 4. OAuth 흐름 설명

### 4.1 인증 플로우

1. **사용자가 "Sign in with Google" 버튼 클릭**

   - Frontend: `authService.login()` 호출
   - Redirect: `http://localhost:8000/auth/login`

2. **백엔드에서 Google OAuth URL 생성**

   - State 생성 및 세션에 저장 (CSRF 방지)
   - Redirect: Google 로그인 페이지

3. **사용자가 Google 계정으로 로그인 및 권한 승인**

   - Google에서 승인 후 콜백 URL로 리다이렉트
   - Redirect: `http://localhost:8000/auth/callback?code=...&state=...`

4. **백엔드에서 인증 코드 처리**

   - State 검증
   - 인증 코드를 액세스 토큰으로 교환
   - 사용자 정보 및 관리자 권한 확인
   - 세션에 사용자 정보 저장
   - Redirect: Frontend (`http://localhost:5173`)

5. **프론트엔드에서 인증 상태 확인**
   - `authService.checkAuth()` 호출
   - Backend: `GET /auth/status` (세션 쿠키 포함)
   - 인증된 경우 채팅 UI 표시

### 4.2 세션 관리

- **세션 쿠키**: `workspace_console_session`
- **유효 기간**: 24시간
- **저장 정보**:
  - `access_token`: Google API 호출용
  - `refresh_token`: 토큰 갱신용
  - `user_email`: 사용자 이메일
  - `is_admin`: 관리자 권한 여부
  - `authenticated`: 인증 상태

### 4.3 API 요청

모든 A2A API 요청은 `credentials: 'include'` 옵션으로 세션 쿠키를 포함:

```typescript
const response = await fetch(`${baseUrl}/a2a/app`, {
  method: "POST",
  headers: {
    "Content-Type": "application/json",
  },
  credentials: "include", // 세션 쿠키 포함
  body: JSON.stringify(request),
});
```

## 5. 보안 고려사항

### 5.1 개발 환경

- HTTP 허용 (localhost)
- Session cookie의 `https_only=False`

### 5.2 프로덕션 환경

반드시 다음 설정을 변경하세요:

1. **HTTPS 사용**:

   ```python
   app.add_middleware(
       SessionMiddleware,
       secret_key=SESSION_SECRET_KEY,
       https_only=True,  # HTTPS만 허용
       same_site="strict",  # CSRF 보호 강화
   )
   ```

2. **환경 변수 보안**:

   - `.env` 파일은 절대 Git에 커밋하지 않기
   - Secret Manager 등 보안 저장소 사용

3. **CORS 설정**:

   ```env
   ALLOWED_ORIGINS=https://your-frontend-domain.com
   ```

4. **리다이렉트 URI**:
   - GCP Console에 프로덕션 URL 추가
   - 환경 변수에 프로덕션 URL 설정

## 6. 트러블슈팅

### 6.1 "Invalid state parameter" 오류

**원인**: CSRF 검증 실패
**해결**:

- 브라우저 쿠키가 활성화되어 있는지 확인
- 세션 쿠키가 제대로 저장되는지 개발자 도구에서 확인

### 6.2 "redirect_uri_mismatch" 오류

**원인**: GCP에 등록된 리다이렉트 URI와 실제 요청 URI 불일치
**해결**:

- GCP Console에서 올바른 리다이렉트 URI 추가
- `OAUTH_REDIRECT_URI` 환경 변수 확인

### 6.3 CORS 오류

**원인**: 프론트엔드 origin이 백엔드 CORS 설정에 없음
**해결**:

```env
ALLOWED_ORIGINS=http://localhost:5173,http://localhost:3000
```

### 6.4 세션이 유지되지 않음

**원인**: 쿠키 설정 문제
**해결**:

- `credentials: 'include'` 옵션이 모든 fetch 요청에 포함되어 있는지 확인
- 브라우저 개발자 도구의 Application 탭에서 쿠키 확인

## 7. 테스트

### 7.1 로컬 환경에서 테스트

1. 백엔드 시작:

   ```bash
   cd workspace-console-manager
   uv run uvicorn app.server:app --reload
   ```

2. 프론트엔드 시작:

   ```bash
   cd client
   npm run dev
   ```

3. 브라우저에서 `http://localhost:5173` 접속

4. "Sign in with Google" 버튼 클릭

5. Google 계정으로 로그인

6. 권한 승인 후 채팅 UI로 리다이렉트 확인

### 7.2 인증 상태 확인

브라우저 개발자 도구 콘솔에서:

```javascript
// 인증 상태 확인
fetch("http://localhost:8000/auth/status", {
  credentials: "include",
})
  .then((r) => r.json())
  .then(console.log);

// 로그아웃
fetch("http://localhost:8000/auth/logout", {
  method: "POST",
  credentials: "include",
})
  .then((r) => r.json())
  .then(console.log);
```

## 8. 참고 자료

- [Google OAuth 2.0 문서](https://developers.google.com/identity/protocols/oauth2)
- [FastAPI Session Middleware](https://www.starlette.io/middleware/#sessionmiddleware)
- [CORS 설정](https://fastapi.tiangolo.com/tutorial/cors/)
