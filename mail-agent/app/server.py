# Copyright 2025 Google LLC
# Licensed under the Apache License, Version 2.0...

import os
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
from fastapi import FastAPI
from google.adk.a2a.executor.a2a_agent_executor import A2aAgentExecutor
from google.adk.a2a.utils.agent_card_builder import AgentCardBuilder
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.cloud import logging as google_cloud_logging

from app.agent import app as adk_app
from app.app_utils.typing import Feedback

import logging as stdlib_logging

# 로깅 설정
stdlib_logging.basicConfig(
    level=stdlib_logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
stdlib_logger = stdlib_logging.getLogger(__name__)

# Google Cloud Logging 설정
# _, project_id = google.auth.default()
# logging_client = google_cloud_logging.Client()
# logger = logging_client.logger(__name__)


shared_session_service = InMemorySessionService()


# Runner 설정
runner = Runner(
    app=adk_app,
    session_service=shared_session_service,
)

# -------------------------------------------------------------------------
# 🚨 핵심 수정: SessionAwareRequestHandler
# -------------------------------------------------------------------------
from a2a.server.request_handlers import DefaultRequestHandler
import json
from google.adk.sessions.session import Session
from google.adk.sessions.in_memory_session_service import InMemorySessionService

logger = stdlib_logging.getLogger(__name__)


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


request_handler = SessionPersistenceRequestHandler(
    agent_executor=A2aAgentExecutor(runner=runner),
    task_store=InMemoryTaskStore(),
    session_service=shared_session_service,
)

A2A_RPC_PATH = f"/a2a/{adk_app.name}"


async def build_dynamic_agent_card() -> AgentCard:
    agent_card_builder = AgentCardBuilder(
        agent=adk_app.root_agent,
        capabilities=AgentCapabilities(streaming=True),
        rpc_url=f"{os.getenv('APP_URL', 'http://0.0.0.0:8002')}{A2A_RPC_PATH}",
        agent_version=os.getenv("AGENT_VERSION", "0.1.0"),
    )
    agent_card = await agent_card_builder.build()
    return agent_card


@asynccontextmanager
async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
    agent_card = await build_dynamic_agent_card()
    a2a_app = A2AFastAPIApplication(agent_card=agent_card, http_handler=request_handler)
    a2a_app.add_routes_to_app(
        app_instance,
        agent_card_url=f"{A2A_RPC_PATH}{AGENT_CARD_WELL_KNOWN_PATH}",
        rpc_url=A2A_RPC_PATH,
        extended_agent_card_url=f"{A2A_RPC_PATH}{EXTENDED_AGENT_CARD_PATH}",
    )
    yield


app = FastAPI(
    title="mail-agent",
    description="API for interacting with the Agent mail-agent",
    lifespan=lifespan,
)


@app.post("/feedback")
def collect_feedback(feedback: Feedback) -> dict[str, str]:
    stdlib_logger.info(feedback.model_dump())
    return {"status": "success"}


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8002"))
    uvicorn.run(app, host="0.0.0.0", port=port)
