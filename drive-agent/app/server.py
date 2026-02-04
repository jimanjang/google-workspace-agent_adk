# Copyright 2025 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import logging

from a2a.server.apps import A2AFastAPIApplication
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import AgentCapabilities, AgentCard
from a2a.utils.constants import (
    AGENT_CARD_WELL_KNOWN_PATH,
    EXTENDED_AGENT_CARD_PATH,
)
from fastapi import FastAPI, Request
from google.adk.a2a.executor.a2a_agent_executor import A2aAgentExecutor
from google.adk.a2a.utils.agent_card_builder import AgentCardBuilder
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.cloud import logging as google_cloud_logging

from app.agent import app as adk_app
import dotenv
from google.adk.sessions.session import Session

# Load environment variables
dotenv.load_dotenv()

# Logging setup
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

# Initialize Google Cloud logging if needed
# try:
#     _, project_id = google.auth.default()
#     logging_client = google_cloud_logging.Client()
#     gcp_logger = logging_client.logger(__name__)
# except Exception as e:
#     logger.warning(f"Failed to initialize Google Cloud Logging: {e}")


# ----------------- ADK component setup -----------------

shared_session_service = InMemorySessionService()


class SessionPersistenceRequestHandler(DefaultRequestHandler):

    def __init__(
        self, agent_executor, task_store, session_service: InMemorySessionService
    ):
        super().__init__(agent_executor=agent_executor, task_store=task_store)
        self.session_service = session_service
        self.app_name = "app"
        self.user_id = ""

        logger.info("🔧 SessionPersistenceRequestHandler initialized.")

    # --------------------------------------------------------
    # 1) Extract session_id from params / message.parts
    # --------------------------------------------------------
    def _extract_session_id(self, params):
        logger.info("🧩 Extracting session_id from incoming params...")

        logger.info(f"📨 Params received: {params}")

        try:
            parts = getattr(params.message, "parts", [])
            logger.info(f"📦 Message parts count: {len(parts)}")

            for idx, part in enumerate(parts):
                text = getattr(part.root, "text", None)
                logger.info(f"  → Part[{idx}] text={text[:100] if text else None!r}...")

                if text:
                    # New format: [SYSTEM:SESSION_ID=xxx]
                    if "[SYSTEM:SESSION_ID=" in text:
                        start = text.find("[SYSTEM:SESSION_ID=") + len(
                            "[SYSTEM:SESSION_ID="
                        )
                        end = text.find("]", start)
                        if end > start:
                            session_id = text[start:end].strip()
                            logger.info(
                                f"🔑 Extracted session_id (new format): {session_id}"
                            )
                            return session_id
                    # Legacy format: __session_id:xxx
                    elif text.startswith("__session_id:"):
                        session_id = text.replace("__session_id:", "").strip()
                        logger.info(
                            f"🔑 Extracted session_id (legacy format): {session_id}"
                        )
                        return session_id
        except Exception as e:
            logger.error(f"❗ Exception while extracting session_id: {e}")

        # Fallback to params.session_id
        if hasattr(params, "session_id"):
            fallback_id = getattr(params, "session_id", None)
            logger.info(f"🔑 Fallback session_id from params.session_id: {fallback_id}")
            return fallback_id

        logger.warning("⚠ No session_id found in message or params.")
        return None

    # --------------------------------------------------------
    # 2) Ensure session exists in SessionService
    # --------------------------------------------------------
    async def _ensure_session(self, session_id: str) -> Session:
        logger.info(f"🔍 Ensuring session exists for session_id={session_id}")

        if not session_id:
            logger.warning("⚠ session_id is None — cannot ensure session.")
            return None

        existing = await self.session_service.get_session(
            app_name=self.app_name,
            user_id=self.user_id,
            session_id=session_id,
        )

        if existing:
            logger.info(f"📂 Found existing session: {session_id}")
            logger.info(
                f"  → Current session.state keys: {list(existing.state.keys())}"
            )
            return existing

        # Create a new session
        session = await self.session_service.create_session(
            app_name=self.app_name,
            user_id=self.user_id,
            session_id=session_id,
            state={},
        )

        logger.info(f"🆕 Created new session in SessionService: {session_id}")
        return session

    # --------------------------------------------------------
    # Inject session_id into params
    # --------------------------------------------------------
    def _inject_session_into_message(self, params, session_id):
        if not session_id:
            return params

        # ADK가 실제 사용하는 세션 키는 contextId 이므로, 여기를 override 해야 한다.
        if hasattr(params.message, "contextId"):
            logger.info(f"🔧 Overriding message.contextId -> {session_id}")
            params.message.contextId = session_id

        # params.session_id 도 세팅
        if hasattr(params, "session_id"):
            params.session_id = session_id

        return params

    # --------------------------------------------------------
    # 3) MAIN: Before agent execution
    # --------------------------------------------------------
    async def on_message_send(self, params, context=None):
        logger.info("📨 on_message_send() triggered.")

        # Extract session id
        session_id = self._extract_session_id(params)
        logger.info(f"👉 Final extracted session_id = {session_id}")

        if not session_id:
            logger.error("❌ No session_id extracted — cannot continue.")
            return await super().on_message_send(params, context)

        # ⭐⭐⭐ KEY FIX ⭐⭐⭐
        # ADK는 contextId를 세션키로 무조건 사용하므로 반드시 override 해야 한다.
        if hasattr(params.message, "contextId"):
            logger.info(f"🔧 Overriding params.message.contextId -> {session_id}")
            params.message.contextId = session_id
        else:
            logger.warning("⚠ params.message has no contextId attribute")

        # Ensure session exists
        session = await self._ensure_session(session_id)

        if session:
            logger.info(f"💾 Storing client_session_id={session_id} into session.state")
            session.state["client_session_id"] = session_id
            logger.info(f"  → Updated session.state keys: {list(session.state.keys())}")

        # Continue original pipeline
        return await super().on_message_send(params, context)

    # --------------------------------------------------------
    # 4) STREAMING
    # --------------------------------------------------------
    def on_message_send_stream(self, params, context=None):
        logger.info("📡 on_message_send_stream() triggered.")

        session_id = self._extract_session_id(params)
        logger.info(f"📡 STREAM session_id={session_id}")

        return super().on_message_send_stream(params, context)


A2A_RPC_PATH = f"/a2a/{adk_app.name}"

runner = Runner(app=adk_app, session_service=InMemorySessionService())

custom_executor = A2aAgentExecutor(runner=runner)

request_handler = SessionPersistenceRequestHandler(
    agent_executor=custom_executor,
    task_store=InMemoryTaskStore(),
    session_service=shared_session_service,
)


async def build_dynamic_agent_card() -> AgentCard:
    """Builds the Agent Card dynamically from the root_agent."""
    try:
        base_url = os.getenv("APP_URL", "http://127.0.0.1:8003")
        rpc_url = f"{base_url}{A2A_RPC_PATH}"
        agent_version = os.getenv("AGENT_VERSION", "0.1.0")

        logger.info("🧩 [AgentCard Build Info] Starting build process.")
        logger.debug(f" - adk_app.root_agent.name: {adk_app.root_agent.name}")
        logger.debug(f" - rpc_url: {rpc_url}")

        agent_card_builder = AgentCardBuilder(
            agent=adk_app.root_agent,
            capabilities=AgentCapabilities(streaming=True),
            rpc_url=rpc_url,
            agent_version=agent_version,
        )
        agent_card = await agent_card_builder.build()
        logger.info("✅ AgentCard successfully built.")
        return agent_card

    except Exception as e:
        logger.error(f"❌ Error building AgentCard: {e}", exc_info=True)
        raise


@asynccontextmanager
async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
    logger.info("🚀 lifespan() called: Starting server startup process.")
    try:
        agent_card = await build_dynamic_agent_card()

        a2a_app = A2AFastAPIApplication(
            agent_card=agent_card, http_handler=request_handler
        )
        a2a_app.add_routes_to_app(
            app_instance,
            agent_card_url=f"{A2A_RPC_PATH}{AGENT_CARD_WELL_KNOWN_PATH}",
            rpc_url=A2A_RPC_PATH,
            extended_agent_card_url=f"{A2A_RPC_PATH}{EXTENDED_AGENT_CARD_PATH}",
        )
        logger.info(f"✅ A2A routes registered on port 8003.")
    except Exception as e:
        logger.error(f"❌ Error during lifespan setup: {e}", exc_info=True)
    yield


app = FastAPI(
    title="drive-agent",
    description="API for interacting with the Agent drive-agent",
    lifespan=lifespan,
)


@app.middleware("http")
async def debug_middleware(request, call_next):
    logger.debug(f"\n🧩 FastAPI Request Path: {request.url.path}")
    response = await call_next(request)
    logger.debug(f"🧩 FastAPI Response Status: {response.status_code}")
    return response


# =============================================================================
# Dashboard REST API Endpoints
# =============================================================================

from app.monitor_tools import (
    get_activities,
    get_alerts,
    calculate_stats,
    sync_drive_changes,
)


@app.get("/api/dashboard/activities")
async def api_get_activities(user_email: str, limit: int = 50, offset: int = 0):
    """
    활동 타임라인을 조회합니다.

    Args:
        user_email: 조회 대상 사용자 이메일
        limit: 반환할 최대 항목 수 (기본 50)
        offset: 페이지네이션 오프셋

    Returns:
        활동 이력 리스트
    """
    logger.info(f"📋 API: Getting activities for {user_email}")

    try:
        activities = get_activities(user_email, limit=limit, offset=offset)
        return {
            "status": "success",
            "user_email": user_email,
            "count": len(activities),
            "offset": offset,
            "limit": limit,
            "activities": activities,
        }
    except Exception as e:
        logger.error(f"❌ API Error: {e}")
        return {
            "status": "error",
            "message": str(e),
        }


@app.get("/api/dashboard/stats")
async def api_get_stats(user_email: str):
    """
    통계 데이터를 조회합니다.

    파일 타입별 분포, 일별 활동량, 공개 파일 수 등을 포함합니다.
    """
    logger.info(f"📊 API: Getting stats for {user_email}")

    try:
        stats = calculate_stats(user_email)
        return {
            "status": "success",
            "user_email": user_email,
            **stats,
        }
    except Exception as e:
        logger.error(f"❌ API Error: {e}")
        return {
            "status": "error",
            "message": str(e),
        }


@app.get("/api/dashboard/alerts")
async def api_get_alerts(user_email: str, limit: int = 20):
    """
    보안 경고를 조회합니다.

    외부 공유 감지 등 보안 관련 이벤트를 반환합니다.
    """
    logger.info(f"⚠️ API: Getting alerts for {user_email}")

    try:
        alerts = get_alerts(user_email, limit=limit)
        return {
            "status": "success",
            "user_email": user_email,
            "count": len(alerts),
            "alerts": alerts,
        }
    except Exception as e:
        logger.error(f"❌ API Error: {e}")
        return {
            "status": "error",
            "message": str(e),
        }


@app.post("/api/dashboard/sync")
async def api_sync_changes(user_email: str):
    """
    드라이브 변경 사항을 수동으로 동기화합니다.

    Changes API를 호출하여 최신 변경 사항을 가져오고
    활동 이력으로 저장합니다.
    """
    logger.info(f"🔄 API: Syncing changes for {user_email}")

    try:
        result = sync_drive_changes(user_email)
        return {
            "status": result.get("status", "unknown"),
            "user_email": user_email,
            **result,
        }
    except Exception as e:
        logger.error(f"❌ API Error: {e}")
        return {
            "status": "error",
            "message": str(e),
        }


@app.get("/api/dashboard/health")
async def api_dashboard_health():
    """Dashboard API 상태 확인용 엔드포인트"""
    return {
        "status": "healthy",
        "service": "drive-agent-dashboard",
        "endpoints": [
            "/api/dashboard/activities",
            "/api/dashboard/stats",
            "/api/dashboard/alerts",
            "/api/dashboard/sync",
        ],
    }


# Main execution
if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8003"))
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="info")
