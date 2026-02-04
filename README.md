# Netkiller GWS Agent

A multi-agent system for Google Workspace administration, built with **Google ADK (Agent Development Kit)** and **A2A (Agent-to-Agent) protocol**. The system provides an intelligent conversational interface for managing users, Drive files, email security, and organizational policies.

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![Node.js 18+](https://img.shields.io/badge/node.js-18+-green.svg)](https://nodejs.org/)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
[![Google Cloud](https://img.shields.io/badge/Google%20Cloud-Vertex%20AI-4285F4.svg)](https://cloud.google.com/vertex-ai)

---

## 목차

- [아키텍처 개요](#-아키텍처-개요)
- [컴포넌트](#-컴포넌트)
- [시스템 흐름](#-시스템-흐름)
- [기술 스택](#-기술-스택)
- [사전 요구사항](#-사전-요구사항)
- [GCP 최초 설정](#-gcp-최초-설정-first-time-setup)
- [로컬 설치 및 실행](#-로컬-설치-및-실행)
- [환경 변수 설정](#-환경-변수-설정)
- [주요 기능](#-주요-기능)
- [프로젝트 구조](#-프로젝트-구조)
- [Cloud Run 배포](#-cloud-run-배포)
- [트러블슈팅](#-트러블슈팅-troubleshooting)
- [기여하기](#-기여하기)

---

## 아키텍처 개요

```mermaid
graph TB
    subgraph Client["Client"]
        UI["React Chat UI :5173"]
    end

    subgraph Orchestrator["Orchestrator"]
        WCM["workspace-console-manager :8000"]
        Engine["WorkspaceEngine"]
        Planner["RAG-based AI Planner"]
    end

    subgraph RemoteAgents["Remote Agents - A2A"]
        UA["user-agent :8001"]
        MA["mail-agent :8002"]
        DA["drive-agent :8003"]
    end

    subgraph Dashboards["Dashboard Servers"]
        PD["policy-dashboard :8091"]
        SD["session-dashboard :8090"]
    end

    subgraph External["External Services"]
        Redis[("Redis / Memorystore")]
        GWS["Google Workspace APIs"]
        VertexAI["Vertex AI (Gemini)"]
        RAG["Vertex AI RAG Engine"]
        SecretMgr["Secret Manager"]
        SG["SendGrid"]
    end

    UI -->|"SSE Stream"| WCM
    WCM --> Engine
    Engine --> Planner
    Engine -->|"A2A"| UA
    Engine -->|"A2A"| MA
    Engine -->|"A2A"| DA

    UA --> GWS
    UA --> RAG
    MA --> GWS
    MA --> SG
    DA --> GWS
    PD --> GWS

    WCM --> VertexAI
    UA --> VertexAI
    MA --> VertexAI
    DA --> VertexAI

    UA --> Redis
    MA --> Redis
    DA --> Redis
    SD --> Redis

    UA --> SecretMgr
    MA --> SecretMgr
    DA --> SecretMgr
```

---

## 컴포넌트

### 핵심 서비스

| 컴포넌트                      | 포트 | 설명                                                                                    |
| ----------------------------- | ---- | --------------------------------------------------------------------------------------- |
| **workspace-console-manager** | 8000 | 메인 오케스트레이터. OAuth 인증, RAG 기반 AI Planner, LLM 의도 분류, A2A RPC 엔드포인트 |
| **user-agent**                | 8001 | Google Workspace 사용자 관리. Vertex AI RAG 기반 자연어→Admin SDK 쿼리 변환             |
| **mail-agent**                | 8002 | 이메일 보안 파이프라인. 스팸/첨부파일 분석, 위험도 평가, SendGrid 보고서 발송           |
| **drive-agent**               | 8003 | 드라이브 관리. 권한 스캔/정리, 파일 검색(Smart Search), 파일 이동, 활동 모니터링        |

### 대시보드 서비스

| 컴포넌트                     | 포트 | 설명                                                         |
| ---------------------------- | ---- | ------------------------------------------------------------ |
| **policy-dashboard-server**  | 8091 | Chrome 정책(URL 차단) 및 Cloud Identity 2FA 설정 관리 API    |
| **session-dashboard-server** | 8090 | Redis 세션 모니터링. 세션 상태, 에이전트별 실패율, 에러 추적 |
| **client**                   | 5173 | React 기반 채팅 UI. A2A 스트리밍, 마크다운 렌더링 지원       |

---

## 시스템 흐름

### 1. 인증 흐름

```
Client → /auth/login → Google OAuth → Session Cookie 발급
                                      (is_admin, user_email 저장)
```

### 2. 요청 처리 흐름

```
1. Client → SSE 연결 (/api/workflow/stream)
2. workspace-console-manager:
   - 컨텍스트 추출 (LLM 기반 파라미터 파싱)
   - AI Planner로 워크플로우 계획 수립
   - Remote Agent 순차/병렬 실행
3. 각 Agent → Google API 호출 → 결과를 Redis에 캐싱
4. 실시간 스트리밍으로 클라이언트에 결과 전송
```

### 3. Intent Recovery (의도 복원)

에이전트가 추가 정보를 요청(need_info)할 경우:

- 원래 요청과 워크플로우 상태를 세션에 저장
- 사용자 응답 시 이전 컨텍스트와 병합하여 작업 재개

### 4. LLM 기반 Intent Classification

사용자 응답의 의도를 자동 분류:

- **패턴 매칭**: "네", "OK", "진행해" → 빠른 확인 감지
- **LLM 폴백**: 애매한 응답은 `_classify_intent_via_llm()`으로 분류
- **Pending Action 관리**: 사용자 확인 대기 작업을 세션에 저장

---

## 기술 스택

### Backend

| 기술                   | 용도                             |
| ---------------------- | -------------------------------- |
| **Python 3.10+**       | 에이전트 및 서버 개발            |
| **FastAPI**            | REST API 서버                    |
| **Google ADK**         | 에이전트 프레임워크              |
| **A2A SDK**            | Agent-to-Agent 통신              |
| **Vertex AI (Gemini)** | LLM 모델 (gemini-2.5-flash)      |
| **Vertex AI RAG**      | 자연어 → Admin SDK 쿼리 변환     |
| **Redis/Memorystore**  | 세션 및 캐시 저장소              |
| **Secret Manager**     | Cloud Run 배포 시 인증 정보 관리 |
| **Tenacity**           | API 재시도 (exponential backoff) |

### Frontend

| 기술                   | 용도            |
| ---------------------- | --------------- |
| **React + TypeScript** | 채팅 UI         |
| **Vite**               | 빌드 도구       |
| **SSE (EventSource)**  | 실시간 스트리밍 |

### Infrastructure

| 기술                | 용도               |
| ------------------- | ------------------ |
| **Cloud Run**       | 컨테이너 배포      |
| **Docker**          | 컨테이너화         |
| **GCP Memorystore** | 관리형 Redis       |
| **SendGrid**        | 이메일 리포트 발송 |

---

## 사전 요구사항

- **Python**: 3.10 ~ 3.13
- **Node.js**: 18+
- **uv**: Python 패키지 관리자 ([설치](https://github.com/astral-sh/uv))
- **Redis**: 세션 및 캐시 저장소
- **Google Cloud 설정**:
  - OAuth 2.0 클라이언트 (웹 애플리케이션)
  - 도메인 전체 위임 서비스 계정 (Domain-Wide Delegation)
  - Vertex AI API 활성화
  - Secret Manager API 활성화 (Cloud Run 배포 시)
- **SendGrid API Key** (mail-agent용)

---

## GCP 최초 설정 (First-Time Setup)

### 1. gcloud CLI 설치 및 설정

```bash
# gcloud CLI 설치 (macOS)
brew install --cask google-cloud-sdk

# 또는 공식 설치 스크립트
curl https://sdk.cloud.google.com | bash
exec -l $SHELL

# 버전 확인
gcloud version
```

### 2. gcloud 프로젝트 설정

```bash
# 로그인
gcloud auth login

# 프로젝트 목록 확인
gcloud projects list

# 프로젝트 설정
gcloud config set project YOUR_PROJECT_ID

# 설정된 프로젝트 확인
gcloud config get project
```

#### 여러 프로젝트를 사용하는 경우 (Configuration 사용)

```bash
# 새 configuration 생성
gcloud config configurations create my-project-config

# configuration에 프로젝트 및 계정 설정
gcloud config set project YOUR_PROJECT_ID
gcloud config set account your-email@example.com

# configuration 목록 확인
gcloud config configurations list

# configuration 전환
gcloud config configurations activate my-project-config
```

### 3. Application Default Credentials (ADC) 설정

> ⚠️ **중요**: ADC는 Python 라이브러리가 GCP API에 인증할 때 사용합니다.  
> gcloud 프로젝트를 전환한 후에도 ADC가 이전 프로젝트를 가리킬 수 있으므로 반드시 재설정하세요.

```bash
# ADC 로그인 (브라우저 인증 진행)
gcloud auth application-default login

# Quota 프로젝트 설정 (Vertex AI 등에서 필요)
gcloud auth application-default set-quota-project YOUR_PROJECT_ID

# 현재 ADC 확인
cat ~/.config/gcloud/application_default_credentials.json | jq '.quota_project_id'
```

### 4. 서비스 계정 설정 (Domain-Wide Delegation)

Google Workspace API를 사용하려면 **도메인 전체 위임(Domain-Wide Delegation)** 권한이 있는 서비스 계정이 필요합니다.

#### 4.1 서비스 계정 파일 다운로드 (권장)

> **이미 설정된 서비스 계정 사용하기**
>
> 프로젝트에서 사용하는 서비스 계정 JSON 파일은 아래 Google Drive 폴더에 업로드되어 있습니다:
>
> **[서비스 계정 다운로드 링크](https://drive.google.com/drive/folders/1De6Pr2oSNszM0UcTSMyjz70btaL4US6i?usp=drive_link)**
>
> ⚠️ **권한이 없으신 경우**: 위 링크에서 "액세스 요청" 버튼을 클릭하여 관리자(**aron.kim@netkiller.com**)에게 권한을 요청하세요.
>
> 다운로드 후 프로젝트 루트 또는 각 에이전트 폴더에 `service-account.json`으로 저장합니다.

#### 4.2 Domain-Wide Delegation 설정 (Google Admin Console)

1. [Google Admin Console](https://admin.google.com) 접속
2. **보안 > API 제어 > 도메인 전체 위임 관리** 이동
3. **새로 추가** 클릭
4. 서비스 계정 클라이언트 ID 입력 (서비스 계정 세부정보에서 확인)
5. 필요한 OAuth 범위 추가:

```
https://www.googleapis.com/auth/admin.directory.user.readonly
https://www.googleapis.com/auth/admin.directory.orgunit.readonly
https://www.googleapis.com/auth/gmail.readonly
https://www.googleapis.com/auth/drive.readonly
https://www.googleapis.com/auth/drive.file
```

### 5. 필수 API 활성화

```bash
# Vertex AI API
gcloud services enable aiplatform.googleapis.com

# Secret Manager API
gcloud services enable secretmanager.googleapis.com

# Admin SDK API
gcloud services enable admin.googleapis.com

# Gmail API
gcloud services enable gmail.googleapis.com

# Drive API
gcloud services enable drive.googleapis.com

# Cloud Run API (배포 시)
gcloud services enable run.googleapis.com

# 활성화된 API 목록 확인
gcloud services list --enabled
```

### 6. OAuth 2.0 클라이언트 설정

1. [Google Cloud Console > API 및 서비스 > 사용자 인증 정보](https://console.cloud.google.com/apis/credentials) 이동
2. **사용자 인증 정보 만들기 > OAuth 클라이언트 ID** 선택
3. 애플리케이션 유형: **웹 애플리케이션**
4. 승인된 리디렉션 URI 추가:
   - 로컬: `http://localhost:8000/auth/callback`
   - Cloud Run: `https://YOUR_SERVICE_URL/auth/callback`
5. 생성된 **클라이언트 ID**와 **클라이언트 보안 비밀번호**를 `.env`에 설정

---

## 로컬 설치 및 실행

### 1. Redis 실행

```bash
# Docker 사용
docker run -d --name redis -p 6379:6379 redis:alpine

# 또는 로컬 설치
brew install redis && redis-server
```

### 2. 각 서비스 실행

**터미널 1: workspace-console-manager (오케스트레이터)**

```bash
cd workspace-console-manager
cp .env.example .env  # 환경 변수 설정
uv sync
uv run uvicorn app.server:app --host localhost --port 8000 --reload
```

**터미널 2: user-agent**

```bash
cd user-agent
cp .env.example .env  # 환경 변수 설정
uv sync
uv run uvicorn app.server:app --host localhost --port 8001 --reload
```

**터미널 3: mail-agent**

```bash
cd mail-agent
cp .env.example .env  # 환경 변수 설정
uv sync
uv run uvicorn app.server:app --host localhost --port 8002 --reload
```

**터미널 4: drive-agent**

```bash
cd drive-agent
cp .env.example .env  # 환경 변수 설정
uv sync
uv run uvicorn app.server:app --host localhost --port 8003 --reload
```

**터미널 5: client**

```bash
cd client
cp .env.example .env  # 환경 변수 설정
npm install
npm run dev -- --host --port 5173
```

**터미널 6 (선택): policy-dashboard-server**

```bash
cd policy-dashboard-server
cp .env.example .env  # 환경 변수 설정
uv sync
uv run uvicorn app.main:app --host localhost --port 8091 --reload
```

**터미널 7 (선택): session-dashboard-server**

```bash
cd session-dashboard-server
uv sync
uv run uvicorn app.main:app --host localhost --port 8090 --reload
```

### 3. 접속

브라우저에서 `http://localhost:5173` 접속 후 Google 로그인

---

## 환경 변수 설정

### workspace-console-manager/.env

```bash
# Google OAuth
GOOGLE_CLIENT_ID=your-client-id.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=your-client-secret

# Vertex AI
GOOGLE_GENAI_USE_VERTEXAI=1
GOOGLE_CLOUD_PROJECT=your-project-id
GOOGLE_CLOUD_QUOTA_PROJECT=your-project-id
GOOGLE_CLOUD_LOCATION=us-central1

# Service Account (Domain-Wide Delegation)
SERVICE_ACCOUNT_FILE=/path/to/service-account.json
SERVICE_ACCOUNT_DELEGATED_USER=admin@yourdomain.com

# Session
SESSION_SECRET_KEY=your-random-secret-key

# CORS
CLIENT_URL=http://localhost:5173

# Remote Agent URLs (A2A)
USER_AGENT_CARD_URL=http://localhost:8001/a2a/app/.well-known/agent-card.json
MAIL_AGENT_CARD_URL=http://localhost:8002/a2a/app/.well-known/agent-card.json
DRIVE_AGENT_CARD_URL=http://localhost:8003/a2a/app/.well-known/agent-card.json

# Redis (Cloud Run 배포 시 Memorystore 인스턴스 이름)
REDIS_INSTANCE_NAME=
```

### user-agent/.env

```bash
# Google OAuth (optional for local)
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=

# Vertex AI
GOOGLE_GENAI_USE_VERTEXAI=1
GOOGLE_CLOUD_PROJECT=your-project-id
GOOGLE_CLOUD_LOCATION=us-central1

# Service Account
SERVICE_ACCOUNT_FILE=/path/to/service-account.json

# Secret Manager (Cloud Run 배포 시)
SECRET_MANAGER_SECRET_ID=

# Redis
REDIS_URL=redis://localhost:6379/0
SESSION_TTL=3600

# Vertex AI RAG Engine
RAG_CORPUS_NAME=projects/your-project-id/locations/us-central1/ragCorpora/your-corpus-id

# Cloud Run 배포 시
REDIS_INSTANCE_NAME=
```

### mail-agent/.env

```bash
# Google OAuth (optional for local)
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=

# Vertex AI
GOOGLE_GENAI_USE_VERTEXAI=1
GOOGLE_CLOUD_PROJECT=your-project-id
GOOGLE_CLOUD_LOCATION=us-central1

# Service Account
SERVICE_ACCOUNT_FILE=/path/to/service-account.json
SERVICE_ACCOUNT_DELEGATED_USER=admin@yourdomain.com

# Secret Manager (Cloud Run 배포 시)
ABC_APP_SECRET_MANAGER_ID=

# SendGrid
SENDGRID_API_KEY=SG.xxxxxxxxxxxxxxxx
SERVICE_TEAM_ACCOUNT=security-team@yourdomain.com
ADMIN_SENDER_ACCOUNT=noreply@yourdomain.com

# Redis
REDIS_URL=redis://localhost:6379/0
SESSION_TTL=3600

# Cloud Run 배포 시
REDIS_INSTANCE_NAME=
```

### drive-agent/.env

```bash
# Google OAuth (optional for local)
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=

# Vertex AI
GOOGLE_GENAI_USE_VERTEXAI=1
GOOGLE_CLOUD_PROJECT=your-project-id
GOOGLE_CLOUD_LOCATION=us-central1

# Service Account
SERVICE_ACCOUNT_FILE=/path/to/service-account.json
SERVICE_ACCOUNT_DELEGATED_USER=admin@yourdomain.com

# Secret Manager (Cloud Run 배포 시)
ABC_APP_SECRET_MANAGER_ID=

# Redis
REDIS_URL=redis://localhost:6379/0
SESSION_TTL=3600

# Cloud Run 배포 시
REDIS_INSTANCE_NAME=
```

### policy-dashboard-server/.env

```bash
# Google Service Account
SERVICE_ACCOUNT_FILE=/path/to/service-account.json

# Admin email for Domain-Wide Delegation
ADMIN_EMAIL=admin@yourdomain.com

# Google Workspace Customer ID
CUSTOMER_ID=C01234567

# Target Organizational Unit ID (optional)
# ORG_UNIT_ID=03ph8a2z1234567
```

### client/.env

```bash
# Backend API URL
VITE_AGENT_URL=http://localhost:8000
```

---

## 주요 기능

### 사용자 관리 (user-agent)

- 자연어 기반 사용자 검색
- Vertex AI RAG를 활용한 Admin SDK 쿼리 자동 생성
- 조직 단위(OU) 기반 필터링
- 부서별 사용자 조회
- 보관 처리된 사용자 조회

**예시 명령어:**

```
"영업팀 사용자 조회해줘"
"비활성 사용자 찾아줘"
"/Sales OU에 있는 사용자"
"30일 이상 로그인 안 한 사용자"
```

### 이메일 보안 (mail-agent)

- 스팸/피싱 이메일 탐지 및 분석
- 위험도 평가 (HIGH/MEDIUM/LOW)
- 자동 보고서 생성 및 SendGrid를 통한 발송
- 의심 이메일 헤더 분석
- 기간별 이메일 조회

**예시 명령어:**

```
"어제 수신된 메일 스팸 분석해줘"
"2025-01-01부터 2025-01-31까지 메일 보안 검사"
```

### 드라이브 보안 (drive-agent)

- 공개 링크(anyone) 파일 탐지
- 도메인 외부 공유 파일 조회
- 도메인 공유 파일 조회
- 권한 일괄 정리 + **단일 파일 권한 삭제**
- **Smart Search**: 복합 조건 파일 검색 (이름, MIME타입, 날짜)
- **File Mover**: 파일을 지정 폴더로 이동
- **Activity Monitor**: 변경 사항 추적

**예시 명령어:**

```
"외부 공유 파일 찾아서 정리해줘"
"도메인 공유 파일 목록"
"어제 만든 스프레드시트 찾아줘"
"보고서.docx를 마케팅 폴더로 이동해줘"
"특정 파일 권한 삭제해줘"
```

### 정책 관리 (policy-dashboard-server)

- Chrome URL 차단/허용 정책 관리
- Cloud Identity 2FA 강제 설정
- 사용자별 2FA 등록 현황 조회

---

## 프로젝트 구조

```
a2a-project/
├── workspace-console-manager/      # 메인 오케스트레이터
│   └── app/
│       ├── agent.py               # Root Agent 및 Remote Agent 연결
│       ├── engine.py              # WorkspaceEngine (워크플로우 실행)
│       ├── planner.py             # AI Planner (작업 계획 수립)
│       ├── server.py              # FastAPI 서버 (A2A, OAuth)
│       └── session_manager.py     # Redis 세션 관리
│
├── user-agent/                    # 사용자 관리 에이전트
│   └── app/
│       ├── agent.py              # Root/Fetch Agent 정의
│       ├── fetch_user.py         # Admin SDK 사용자 조회
│       ├── query_rag.py          # Vertex AI RAG 기반 쿼리 생성
│       └── session_tools.py      # 세션 저장/조회 도구
│   └── knowledge_base.md         # RAG용 Admin SDK 문서
│
├── mail-agent/                    # 이메일 보안 에이전트
│   └── app/
│       ├── agent.py              # Pipeline Agent 구조
│       ├── fetch_tools.py        # Gmail API 조회
│       ├── classify_tools.py     # 스팸 분석 도구
│       └── report_tools.py       # 보고서 생성/발송
│
├── drive-agent/                   # 드라이브 보안 에이전트
│   └── app/
│       ├── agent.py              # Root/Cleanup Agent
│       ├── drive_tools.py        # 권한 스캔/정리, 검색, 이동
│       └── monitor_tools.py      # Activity Monitor
│
├── policy-dashboard-server/       # 정책 관리 API
│   └── app/
│       ├── main.py               # FastAPI 엔드포인트
│       └── services/             # Chrome Policy, Identity API
│
├── session-dashboard-server/      # 세션 모니터링 API
│   └── app/
│       ├── main.py               # FastAPI 엔드포인트
│       └── redis_service.py      # Redis 조회/분석
│
├── client/                        # React 프론트엔드
│   └── src/
│       ├── App.tsx               # 메인 채팅 UI
│       ├── services/             # A2A 클라이언트, Auth 서비스
│       ├── pages/                # PolicyDashboard, SessionDashboard
│       └── components/           # UI 컴포넌트
│
├── shared/                        # 공유 유틸리티
│
├── README.md                      # 프로젝트 문서 (현재 파일)
├── OAUTH_SETUP.md                 # OAuth 설정 가이드
├── CLOUD_RUN_DEPLOYMENT.md        # Cloud Run 배포 가이드
└── LICENSE                        # Apache 2.0 라이선스
```

---

## Cloud Run 배포

각 컴포넌트는 독립적인 Cloud Run 서비스로 배포됩니다.

### 배포 전 설정

1. **Secret Manager**에 서비스 계정 JSON 저장
2. **Memorystore for Redis** 인스턴스 생성
3. **Serverless VPC Connector** 설정 (Redis 연결용)

### 배포 명령어

```bash
# workspace-console-manager 배포
cd workspace-console-manager
./deploy.sh

# user-agent 배포
cd user-agent
./deploy.sh

# mail-agent 배포
cd mail-agent
./deploy.sh

# drive-agent 배포
cd drive-agent
./deploy.sh

# client 배포
cd client
./deploy.sh
```

상세한 배포 가이드는 [CLOUD_RUN_DEPLOYMENT.md](./CLOUD_RUN_DEPLOYMENT.md)를 참조하세요.

---

## 트러블슈팅 (Troubleshooting)

### 1. Vertex AI 권한 오류

```
403 PERMISSION_DENIED: Permission 'aiplatform.endpoints.predict' denied
```

**원인**: gcloud 프로젝트와 ADC 설정이 불일치하거나 권한이 없음

**해결**:

```bash
# 1. 현재 gcloud 프로젝트 확인
gcloud config get project

# 2. ADC 재설정
gcloud auth application-default login
gcloud auth application-default set-quota-project YOUR_PROJECT_ID

# 3. 서버 재시작
```

### 2. OAuth invalid_grant 오류

```
invalid_grant: Invalid email or User ID
```

**원인**: 저장된 Refresh Token이 현재 계정과 불일치

**해결**:

```bash
# .env 파일에서 토큰 관련 값 확인 및 삭제
# OAuth 재인증 진행
```

### 3. 404 Not Found - /auth/login

**원인**: 서버 초기화 중 에러로 인해 auth 라우터가 등록되지 않음

**해결**:

```bash
# 서버 로그 확인하여 초기화 에러 파악
# 보통 Vertex AI 권한 오류가 원인 → 위의 1번 해결책 적용
```

### 4. gcloud Configuration 전환 후에도 권한 오류

**원인**: gcloud config를 전환해도 ADC는 자동 갱신되지 않음

**해결**:

```bash
# configuration 전환
gcloud config configurations activate my-config

# ADC도 함께 재설정 (필수!)
gcloud auth application-default login
gcloud auth application-default set-quota-project YOUR_PROJECT_ID
```

### 5. Domain-Wide Delegation 오류

```
Delegation denied for user@domain.com
```

**원인**: Admin Console에서 Domain-Wide Delegation 설정이 완료되지 않음

**해결**:

1. Google Admin Console에서 서비스 계정 클라이언트 ID 확인
2. 필요한 OAuth 범위가 모두 추가되었는지 확인
3. 설정 변경 후 최대 24시간 대기 필요

---

## 개발 도구

### 테스트

```bash
# 단위 테스트
uv run pytest tests/

# 커버리지
uv run pytest --cov=app tests/
```

### 코드 품질

```bash
# Linting (Ruff)
uv run ruff check .

# Type checking (MyPy)
uv run mypy app/
```

---

## 기여하기

기여를 환영합니다! 다음 단계를 따라주세요:

1. 이 저장소를 Fork
2. 기능 브랜치 생성 (`git checkout -b feature/amazing-feature`)
3. 변경사항 커밋 (`git commit -m 'Add amazing feature'`)
4. 브랜치에 Push (`git push origin feature/amazing-feature`)
5. Pull Request 생성

---

## 라이선스

이 프로젝트는 Apache License 2.0 하에 배포됩니다. 자세한 내용은 [LICENSE](./LICENSE) 파일을 참조하세요.

---

## 관련 문서

- [Google ADK Documentation](https://github.com/google/adk-python)
- [A2A Protocol Specification](https://github.com/google/A2A)
- [Vertex AI Documentation](https://cloud.google.com/vertex-ai/docs)
- [Google Admin SDK](https://developers.google.com/admin-sdk)
- [Gmail API](https://developers.google.com/gmail/api)
- [Drive API](https://developers.google.com/drive/api)
- [SendGrid Documentation](https://docs.sendgrid.com/)
