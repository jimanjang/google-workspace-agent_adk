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
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from a2a.server.apps import A2AFastAPIApplication
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import AgentCapabilities, AgentCard
from a2a.utils.constants import (
    AGENT_CARD_WELL_KNOWN_PATH,
    EXTENDED_AGENT_CARD_PATH,
)
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from google.adk.a2a.executor.a2a_agent_executor import A2aAgentExecutor
from google.adk.a2a.utils.agent_card_builder import AgentCardBuilder
from google.adk.artifacts.gcs_artifact_service import GcsArtifactService
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.cloud import logging as google_cloud_logging
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider, export

from app.agent import app as adk_app
from app.utils.gcs import create_bucket_if_not_exists
from app.utils.tracing import CloudTraceLoggingSpanExporter
from app.utils.typing import Feedback


import logging


logger = logging.getLogger(__name__)
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)


import dotenv

dotenv.load_dotenv()


# _, project_id = google.auth.default()
# logging_client = google_cloud_logging.Client()
# logger = logging_client.logger(__name__)

# bucket_name = f"gs://{project_id}-workspace-console-manager-logs"
# create_bucket_if_not_exists(
#     bucket_name=bucket_name, project=project_id, location="us-central1"
# )

# provider = TracerProvider()
# processor = export.BatchSpanProcessor(CloudTraceLoggingSpanExporter())
# provider.add_span_processor(processor)
# trace.set_tracer_provider(provider)


A2A_RPC_PATH = f"/a2a/{adk_app.name}"

logger.info(f"ADK App Name: {adk_app.name}")
logger.info(f"A2A RPC Path: {A2A_RPC_PATH}")

SESSION_STORE = {}


class SessionPersistenceRequestHandler(DefaultRequestHandler):

    # -------------------------
    # Extract session_id from params
    # -------------------------
    def _extract_session_id(self, params):
        for part in params.message.parts:
            text = getattr(part.root, "text", None)
            if text and text.startswith("__session_id:"):
                return text.split(":", 1)[1].strip()
        return None

    # -------------------------
    # Bind session_id before subagent call
    # -------------------------
    def _inject_session_into_message(self, params, session_id):
        """Inject session_id only to allowed fields."""

        if not session_id:
            return params

        # ADK MessageSendParams has "session_id" field → safe to inject
        if hasattr(params, "session_id"):
            setattr(params, "session_id", session_id)

        # Inject into message.contextId if available
        if hasattr(params, "message"):
            msg = params.message

            if hasattr(msg, "contextId"):
                setattr(msg, "contextId", session_id)

            elif hasattr(msg, "context_id"):
                setattr(msg, "context_id", session_id)

        logger.info(f"✅ Injected session_id={session_id} into params")

        return params

    # -------------------------
    # STREAMING: message/stream
    # -------------------------
    def on_message_send_stream(self, params, context=None):
        logger.info(f"🔍 on_message_send_stream params: {params}")
        logger.info(f"🔍 on_message_send_stream context: {context}")
        session_id = self._extract_session_id(params)

        logger.info(f"📡 [MAIN] on_message_send_stream session_id={session_id}")

        # Attach session to top-level context for next stages
        self._inject_session_into_message(params, session_id)

        return super().on_message_send_stream(params, context)

    # -------------------------
    # NON-STREAMING: when Main → Mail subagent
    # -------------------------
    async def on_message_send(self, params, context=None):
        session_id = self._extract_session_id(params)

        logger.info(f"📨 [MAIN] on_message_send session_id={session_id}")

        self._inject_session_into_message(params, session_id)

        return await super().on_message_send(params, context)

    # -------------------------
    # BEFORE CHAT IS EXECUTED
    # -------------------------
    async def handle_message(self, params, context=None):
        """Ensures session_id is injected before tools/subagents are executed."""
        session_id = self._extract_session_id(params)
        logger.info(f"🧩 [MAIN] handle_message with session_id={session_id}")

        params = self._inject_session_into_message(params, session_id)

        return await super().handle_message(params, context)


# Context provider for session data
def get_request_context_provider():
    """Returns a function that provides request context including session data."""
    from contextvars import ContextVar
    from typing import Dict, Any

    request_context: ContextVar[Dict[str, Any]] = ContextVar(
        "request_context", default={}
    )

    def context_provider() -> Dict[str, Any]:
        return request_context.get()

    return context_provider, request_context


context_provider_func, request_context_var = get_request_context_provider()

runner = Runner(
    app=adk_app,
    # artifact_service=GcsArtifactService(bucket_name=bucket_name),
    session_service=InMemorySessionService(),
)

custom_executor = A2aAgentExecutor(runner=runner)


async def build_dynamic_agent_card() -> AgentCard:
    """Dynamically build the Agent Card and define gateway metadata."""
    try:
        base_url = os.getenv("APP_URL", "http://127.0.0.1:8000")
        rpc_url = f"{base_url}{A2A_RPC_PATH}"
        agent_version = os.getenv("AGENT_VERSION", "0.1.0")

        logger.info("🧩 [AgentCard Build Info] Starting build process.")

        logger.info("🧩 [AgentCard Build Info] Starting build process.")
        logger.info(f" - adk_app.root_agent.name: {adk_app.root_agent.name}")
        logger.info(f" - rpc_url: {rpc_url}")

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
    """Register A2A routes when the FastAPI server starts."""
    logger.info("🚀 lifespan() called: Registering A2A routes.")
    try:
        agent_card = await build_dynamic_agent_card()

        session_aware_handler = SessionPersistenceRequestHandler(
            agent_executor=custom_executor, task_store=InMemoryTaskStore()
        )

        a2a_app = A2AFastAPIApplication(
            agent_card=agent_card, http_handler=session_aware_handler
        )
        # 🚨 Register POST /a2a/app (A2A RPC) endpoint with FastAPI
        a2a_app.add_routes_to_app(
            app_instance,
            agent_card_url=f"{A2A_RPC_PATH}{AGENT_CARD_WELL_KNOWN_PATH}",
            rpc_url=A2A_RPC_PATH,
            extended_agent_card_url=f"{A2A_RPC_PATH}{EXTENDED_AGENT_CARD_PATH}",
        )
        logger.info("✅ A2A routes registered.")
    except Exception as e:
        logger.error(f"❌ Error during lifespan setup: {e}", exc_info=True)
    yield


app = FastAPI(
    title="workspace-console-manager",
    description="API for interacting with the Agent workspace-console-manager",
    lifespan=lifespan,
)


# CORS Configuration for React Client
client_url = os.getenv("CLIENT_URL")
default_origins = (
    f"{client_url},http://localhost:3000,http://127.0.0.1:5173,http://127.0.0.1:3000"
)

allowed_origins_str = os.getenv(
    "ALLOWED_ORIGINS",
    default_origins,
)
allowed_origins = [origin.strip() for origin in allowed_origins_str.split(",")]

logger.info(f"🌐 CORS allowed origins: {allowed_origins}")


# Custom middleware class to inject session into ContextVar
from starlette.middleware.base import BaseHTTPMiddleware


class SessionContextMiddleware(BaseHTTPMiddleware):
    """Middleware to inject session data into ContextVar."""

    async def dispatch(self, request: Request, call_next):
        logger.info(
            f"🔍 SessionContextMiddleware: Processing {request.method} {request.url.path}"
        )

        try:
            # Extract session data
            session_data = {
                "is_admin": request.session.get("is_admin"),
                "user_email": request.session.get("user_email"),
                "user_name": request.session.get("user_name"),
                "user_picture": request.session.get("user_picture"),
                "authenticated": request.session.get("authenticated"),
            }

            logger.info(
                f"📦 SessionContextMiddleware: Session keys = {list(request.session.keys())}"
            )
            logger.info(
                f"🔐 SessionContextMiddleware: Extracted session_data = {session_data}"
            )

            # Set ContextVar
            request_context_var.set({"session_data": session_data})
            logger.info(f"✅ SessionContextMiddleware: ContextVar updated")
        except Exception as e:
            logger.warning(
                f"⚠️ SessionContextMiddleware: Failed to extract session: {e}"
            )
            request_context_var.set({"session_data": {}})

        response = await call_next(request)
        return response


# Add Session Middleware for OAuth
from starlette.middleware.sessions import SessionMiddleware

# Get secret key from environment or generate one
SESSION_SECRET_KEY = os.getenv("SESSION_SECRET_KEY", secrets.token_urlsafe(32))
logger.info(f"🔐 Session secret key configured")


# IMPORTANT: Add SessionContextMiddleware BEFORE SessionMiddleware
# Middleware execution order is reverse of addition order
app.add_middleware(SessionContextMiddleware)

# Cross-origin cookie support between Cloud Run and local client
# same_site='none' sends cookies on cross-site requests
# same_site='none' requires the Secure flag (https_only=True)
# Cloud Run uses HTTPS, so set https_only=True
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET_KEY,
    session_cookie="workspace_console_session",
    max_age=86400,  # 24 hours
    same_site="none",  # Allow cross-site cookies
    https_only=True,  # Required for SameSite=None (Cloud Run uses HTTPS)
    # domain=".run.app",  # ❌ 작동하지 않음 - Cloud Run은 다른 서브도메인 사용
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)

# Include OAuth authentication routes
from app.auth_endpoints import router as auth_router

app.include_router(auth_router)
logger.info("✅ OAuth authentication routes registered")


# =============================================================================
# SSE Streaming Endpoint for Real-time Workflow Updates
# =============================================================================
from fastapi.responses import StreamingResponse
from pydantic import BaseModel


class WorkflowStreamRequest(BaseModel):
    session_id: str
    query: str


@app.post("/api/workflow/stream")
async def stream_workflow(request: WorkflowStreamRequest):
    """
    SSE endpoint for streaming workflow execution.
    Each step result is sent as a Server-Sent Event immediately upon completion.
    """
    from app.agent import run_workspace_streaming
    import json

    async def event_generator():
        try:
            async for event in run_workspace_streaming(
                request.session_id, request.query
            ):
                # Format as SSE
                data = json.dumps(event, ensure_ascii=False)
                yield f"data: {data}\n\n"

            # Send done signal
            yield "data: [DONE]\n\n"

        except Exception as e:
            logger.error(f"❌ Streaming error: {e}")
            error_event = json.dumps({"type": "error", "message": str(e)})
            yield f"data: {error_event}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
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

    port = int(os.getenv("PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="debug")
