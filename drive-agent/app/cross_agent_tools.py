# app/cross_agent_tools.py
"""
Cross-Agent Session Tools for Drive Agent

Enables reading data from other agents' session storage (e.g., user-agent).
All agents share the same Redis key pattern: session:{session_id}:{agent}:{data_type}
"""
import logging
from typing import Dict, Any, Optional
from google.adk.tools import FunctionTool, ToolContext

from .session_manager import (
    extract_session_id,
    get_session_data,
)

logger = logging.getLogger("cross_agent_tools")
logger.setLevel(logging.INFO)


# =============================================================================
# Cross-Agent Read: User Agent Data
# =============================================================================
async def get_user_list_from_user_agent(tool_context: ToolContext) -> Dict[str, Any]:
    """
    Reads user list saved by user-agent from Redis session.

    This enables drive-agent to access the list of users that user-agent
    queried previously within the same session.

    Returns:
        Dict containing:
        - user_emails: List of user email addresses
        - admin_email: Admin email used for the query
        - domain: Domain used for the query
        - count: Number of users
        - query_condition: The query that was used
    """
    session_id = extract_session_id(tool_context)

    logger.info(f"🔗 [CROSS-AGENT] Reading user-agent data for session: {session_id}")

    # Read from user-agent's namespace
    data = get_session_data(session_id, "user", "list")

    if data:
        user_emails = data.get("user_emails", [])
        count = data.get("count", len(user_emails))

        # 사용자 목록이 비어있는 경우 no_data 상태 반환
        if count == 0 or len(user_emails) == 0:
            query_condition = data.get("query_condition", "조건")
            logger.warning(f"   ⚠️ User list is empty (query: {query_condition})")
            return {
                "status": "no_data",
                "message": f"'{query_condition}'에 해당하는 사용자가 없습니다. 다른 조건으로 조회해 주세요.",
                "user_emails": [],
                "admin_email": data.get("admin_email"),
                "domain": data.get("domain"),
                "count": 0,
                "query_condition": query_condition,
            }

        logger.info(f"   ✅ Found {count} users from user-agent")
        return {
            "status": "success",
            "user_emails": user_emails,
            "admin_email": data.get("admin_email"),
            "domain": data.get("domain"),
            "count": count,
            "query_condition": data.get("query_condition"),
        }
    else:
        logger.warning(f"   ⚠️ No user list found from user-agent")
        return {
            "status": "not_found",
            "message": f"세션에서 유저 목록을 찾을 수 없습니다. 먼저 사용자를 조회해 주세요.",
            "user_emails": [],
        }


# =============================================================================
# Cross-Agent Read: Drive Agent Results (for other agents to read)
# =============================================================================
async def get_drive_result_from_drive_agent(
    tool_context: ToolContext,
) -> Dict[str, Any]:
    """
    Reads drive cleanup results saved by drive-agent from Redis session.

    This enables other agents (e.g., orchestrator) to access drive-agent's
    results within the same session.
    """
    session_id = extract_session_id(tool_context)

    logger.info(f"🔗 [CROSS-AGENT] Reading drive-agent data for session: {session_id}")

    data = get_session_data(session_id, "drive", "result")

    if data:
        logger.info(f"   ✅ Found drive result")
        return {
            "status": "success",
            **data,
        }
    else:
        return {
            "status": "not_found",
            "message": f"No drive result found in session: {session_id}",
        }


# =============================================================================
# Cross-Agent Read: Workflow State
# =============================================================================
async def get_workflow_state(tool_context: ToolContext) -> Dict[str, Any]:
    """
    Reads workflow state from orchestrator's session storage.
    """
    session_id = extract_session_id(tool_context)

    logger.info(f"🔗 [CROSS-AGENT] Reading workflow state for session: {session_id}")

    data = get_session_data(session_id, "workflow", "state")

    if data:
        return {"status": "success", **data}
    else:
        return {"status": "not_found", "message": "No workflow state found"}


# =============================================================================
# Tool Registration
# =============================================================================
get_user_list_from_user_agent_tool = FunctionTool(func=get_user_list_from_user_agent)
get_drive_result_from_drive_agent_tool = FunctionTool(
    func=get_drive_result_from_drive_agent
)
get_workflow_state_tool = FunctionTool(func=get_workflow_state)
