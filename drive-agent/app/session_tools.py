# app/session_tools.py
"""
Drive Agent Session Tools

ADK FunctionTool wrappers for session operations.
Includes cross-agent data access (reading user-agent data).
"""
import logging
from typing import List, Dict, Any, Optional
from pydantic import BaseModel
from google.adk.tools import FunctionTool, ToolContext

from .session_manager import (
    extract_session_id,
    save_drive_result as _save_drive_result,
    get_drive_result as _get_drive_result,
    get_session_data,
)

logger = logging.getLogger("drive_session_tools")
logger.setLevel(logging.INFO)


# =============================================================================
# Session Tool Functions
# =============================================================================
async def save_drive_result_to_session(
    tool_context: ToolContext,
    admin_email: str,
    target_users: List[str],
    total_permissions_removed: int,
    total_errors: int,
    per_user_results: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Drive 권한 정리 결과를 Redis 세션에 저장합니다.

    Args:
        tool_context: ADK 도구 컨텍스트
        admin_email: 관리자 이메일
        target_users: 처리된 유저 목록
        total_permissions_removed: 삭제된 총 권한 수
        total_errors: 총 에러 수
        per_user_results: 유저별 상세 결과

    Returns:
        저장 결과
    """
    session_id = extract_session_id(tool_context)

    logger.info(f"📥 [DRIVE] Saving drive result to session: {session_id}")
    logger.info(f"   Users processed: {len(target_users)}")
    logger.info(f"   Permissions removed: {total_permissions_removed}")

    success = _save_drive_result(
        session_id=session_id,
        admin_email=admin_email,
        target_users=target_users,
        total_permissions_removed=total_permissions_removed,
        total_errors=total_errors,
        per_user_results=per_user_results,
    )

    if success:
        return {
            "status": "saved",
            "session_id": session_id,
            "users_processed": len(target_users),
            "permissions_removed": total_permissions_removed,
        }
    else:
        return {
            "status": "error",
            "message": "Failed to save to Redis",
        }


async def get_drive_result_from_session(tool_context: ToolContext) -> Dict[str, Any]:
    """
    Redis 세션에서 Drive 결과를 조회합니다.
    """
    session_id = extract_session_id(tool_context)

    logger.info(f"📤 [DRIVE] Loading drive result from session: {session_id}")

    data = _get_drive_result(session_id)

    if data:
        return data
    else:
        return {
            "status": "not_found",
            "message": f"No drive result found for session: {session_id}",
        }


# =============================================================================
# Tool Registration
# =============================================================================
save_drive_result_tool = FunctionTool(func=save_drive_result_to_session)
get_drive_result_tool = FunctionTool(func=get_drive_result_from_session)
