# app/session_tools.py
"""
User Agent Session Tools

ADK FunctionTool wrappers for session operations.
"""
import logging
from typing import List, Dict, Any, Optional
from datetime import datetime
from pydantic import BaseModel
from google.adk.tools import FunctionTool, ToolContext
from app.utils.logging_config import setup_logging, log_context

from .session_manager import (
    extract_session_id,
    save_user_list as _save_user_list,
    get_user_list as _get_user_list,
)

setup_logging()
logger = logging.getLogger("user_session_tools")


# =============================================================================
# Pydantic Models
# =============================================================================
class UserListResult(BaseModel):
    """유저 조회 결과"""

    query_condition: str
    admin_email: str
    domain: str
    users: List[Dict[str, Any]]
    user_emails: List[str]
    count: int


# =============================================================================
# Session Tool Functions
# =============================================================================
async def save_user_list_to_session(
    tool_context: ToolContext,
    query_condition: str,
    admin_email: str,
    domain: str,
    users: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    유저 조회 결과를 Redis 세션에 저장합니다.

    Args:
        tool_context: ADK 도구 컨텍스트
        query_condition: 조회 조건 (예: "isArchived=true")
        admin_email: 관리자 이메일
        domain: 도메인
        users: 조회된 유저 목록 (전체 데이터)

    Returns:
        저장 결과 (status, session_id, count)
    """
    session_id = extract_session_id(tool_context)

    # 이메일만 추출
    user_emails = [
        u.get("primaryEmail", u.get("email", ""))
        for u in users
        if u.get("primaryEmail") or u.get("email")
    ]

    logger.info(
        "Saving user list to session %s",
        log_context(
            session_id=session_id,
            query=query_condition,
            admin_email=admin_email,
            domain=domain,
            count=len(user_emails),
        ),
    )

    success = _save_user_list(
        session_id=session_id,
        query_condition=query_condition,
        admin_email=admin_email,
        domain=domain,
        users=users,
        user_emails=user_emails,
    )

    if success:
        return {
            "status": "saved",
            "session_id": session_id,
            "count": len(user_emails),
            "user_emails": user_emails,
        }
    else:
        return {
            "status": "error",
            "message": "Failed to save to Redis",
        }


async def get_user_list_from_session(tool_context: ToolContext) -> Dict[str, Any]:
    """
    Redis 세션에서 유저 목록을 조회합니다.

    Returns:
        저장된 유저 목록 또는 에러
    """
    session_id = extract_session_id(tool_context)

    logger.info("Loading user list from session %s", log_context(session_id=session_id))

    data = _get_user_list(session_id)

    if data:
        logger.info(
            "User list found %s",
            log_context(session_id=session_id, count=data.get("count", 0)),
        )
        return data
    else:
        return {
            "status": "not_found",
            "message": f"No user list found for session: {session_id}",
        }


# =============================================================================
# Tool Registration
# =============================================================================
save_user_list_tool = FunctionTool(func=save_user_list_to_session)
get_user_list_tool = FunctionTool(func=get_user_list_from_session)
