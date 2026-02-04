# app/cross_agent_tools.py
"""
Cross-Agent Session Tools for Mail Agent

Enables reading data from other agents' session storage.
All agents share common Redis key patterns.
"""
import logging
from typing import Dict, Any
from google.adk.tools import FunctionTool, ToolContext
from .session_tools import extract_client_session_id, redis_client
import json

logger = logging.getLogger("cross_agent_tools")
logger.setLevel(logging.INFO)


# =============================================================================
# Cross-Agent Read: User Agent Data
# =============================================================================
async def get_user_list_from_user_agent(tool_context: ToolContext) -> Dict[str, Any]:
    """
    Reads user list saved by user-agent from Redis session.

    Enables mail-agent to access the list of users that user-agent
    queried previously within the same session.
    """
    session_id = extract_client_session_id(tool_context)

    logger.info(f"🔗 [CROSS-AGENT] Reading user-agent data for session: {session_id}")

    if not redis_client:
        return {"status": "error", "message": "Redis unavailable"}

    # user-agent's key pattern
    key = f"session:{session_id}:user:list"
    try:
        data_str = redis_client.get(key)
        if data_str:
            data = json.loads(data_str)
            count = data.get("count", len(data.get("user_emails", [])))
            logger.info(f"   ✅ Found {count} users from user-agent")
            return {
                "status": "success",
                "user_emails": data.get("user_emails", []),
                "admin_email": data.get("admin_email"),
                "domain": data.get("domain"),
                "count": count,
                "query_condition": data.get("query_condition"),
            }
        else:
            return {
                "status": "not_found",
                "message": f"No user list found in session: {session_id}",
                "user_emails": [],
            }
    except Exception as e:
        logger.error(f"   ❌ Error: {e}")
        return {"status": "error", "message": str(e)}


# =============================================================================
# Cross-Agent Read: Drive Agent Results
# =============================================================================
async def get_drive_result_from_drive_agent(
    tool_context: ToolContext,
) -> Dict[str, Any]:
    """
    Reads drive cleanup results saved by drive-agent from Redis session.
    """
    session_id = extract_client_session_id(tool_context)

    logger.info(f"🔗 [CROSS-AGENT] Reading drive-agent data for session: {session_id}")

    if not redis_client:
        return {"status": "error", "message": "Redis unavailable"}

    key = f"session:{session_id}:drive:result"
    try:
        data_str = redis_client.get(key)
        if data_str:
            data = json.loads(data_str)
            logger.info(f"   ✅ Found drive result")
            return {"status": "success", **data}
        return {"status": "not_found", "message": "No drive result found"}
    except Exception as e:
        logger.error(f"   ❌ Error: {e}")
        return {"status": "error", "message": str(e)}


# =============================================================================
# Tool Registration
# =============================================================================
get_user_list_from_user_agent_tool = FunctionTool(func=get_user_list_from_user_agent)
get_drive_result_from_drive_agent_tool = FunctionTool(
    func=get_drive_result_from_drive_agent
)
