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
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import google.auth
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
from google.adk.artifacts.gcs_artifact_service import GcsArtifactService
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.cloud import logging as google_cloud_logging
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider, export
from app.utils.logging_config import setup_logging, log_context

from app.agent import app as adk_app
from app.utils.gcs import create_bucket_if_not_exists
from app.utils.tracing import CloudTraceLoggingSpanExporter
from app.utils.typing import Feedback

from google.adk.sessions.session import Session


_, project_id = google.auth.default()
logging_client = google_cloud_logging.Client()
setup_logging()
logger = logging.getLogger(__name__)

# bucket_name = f"gs://{project_id}-user-agent-logs"
# create_bucket_if_not_exists(
#     bucket_name=bucket_name, project=project_id, location="us-central1"
# )

# provider = TracerProvider()
# processor = export.BatchSpanProcessor(CloudTraceLoggingSpanExporter())
# provider.add_span_processor(processor)
# trace.set_tracer_provider(provider)

import dotenv

dotenv.load_dotenv()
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
        base_url = os.getenv("APP_URL", "http://127.0.0.1:8001")
        rpc_url = f"{base_url}{A2A_RPC_PATH}"
        agent_version = os.getenv("AGENT_VERSION", "0.1.0")

        logger.info(
            "Starting AgentCard build %s",
            log_context(
                agent=adk_app.root_agent.name,
                rpc_url=rpc_url,
                version=agent_version,
            ),
        )
        logger.debug("adk_app.root_agent.name=%s", adk_app.root_agent.name)
        logger.debug("rpc_url=%s", rpc_url)

        agent_card_builder = AgentCardBuilder(
            agent=adk_app.root_agent,
            capabilities=AgentCapabilities(streaming=True),
            rpc_url=rpc_url,
            agent_version=agent_version,
        )
        agent_card = await agent_card_builder.build()
        logger.info("AgentCard successfully built")
        return agent_card

    except Exception as e:
        logger.error("Error building AgentCard", exc_info=True)
        raise


@asynccontextmanager
async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
    logger.info("Starting FastAPI lifespan setup")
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
        logger.info(
            "A2A routes registered %s",
            log_context(port=os.getenv("PORT", "8001"), path=A2A_RPC_PATH),
        )
    except Exception as e:
        logger.error("Error during lifespan setup", exc_info=True)
    yield


# ----------------- Monkey Patching for Debug Logging -----------------
# Preserve references to original functions
orig_on_message_send = DefaultRequestHandler.on_message_send
orig_setup = DefaultRequestHandler._setup_message_execution
orig_run = DefaultRequestHandler._run_event_stream


# Wrapper functions with improved logging
async def debug_on_message_send(self, params, context=None):
    logger.debug("\n🟢 DefaultRequestHandler.on_message_send CALLED")
    logger.debug("params.message: %s", params.message)
    result = await orig_on_message_send(self, params, context)
    logger.debug("🟢 on_message_send RESULT: %s", result)
    return result


async def debug_setup(self, params, context=None):
    logger.debug("\n🟡 _setup_message_execution CALLED")
    logger.debug("params.message: %s", params.message)
    return await orig_setup(self, params, context)


async def debug_run(self, request, queue):
    logger.debug("\n🔵 _run_event_stream CALLED")
    logger.debug("request.task_id: %s", request.task_id)
    return await orig_run(self, request, queue)


# Apply monkey patching
DefaultRequestHandler.on_message_send = debug_on_message_send
DefaultRequestHandler._setup_message_execution = debug_setup
DefaultRequestHandler._run_event_stream = debug_run


logger.info("Request Handler's Executor: %s", request_handler.agent_executor.execute)


app = FastAPI(
    title="user-agent",
    description="API for interacting with the Agent user-agent",
    lifespan=lifespan,
)


@app.middleware("http")
async def debug_middleware(request, call_next):
    logger.debug(f"\n🧩 FastAPI Request Path: {request.url.path}")
    response = await call_next(request)
    logger.debug(f"🧩 FastAPI Response Status: {response.status_code}")
    return response


# Main execution
if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8001"))
    # Add log_level="debug" to enable detailed debug logs
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="debug")
