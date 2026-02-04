# app/cross_agent_tools.py
"""
Cross-Agent Session Tools for Workspace Console Manager

Enables reading data from all agents' session storage.
All agents share the same Redis key pattern: session:{session_id}:{agent}:{data_type}
"""
import logging
from typing import Dict, Any
from .session_manager import get_session_data

logger = logging.getLogger("cross_agent_tools")
logger.setLevel(logging.INFO)


# =============================================================================
# Cross-Agent Read Functions (Non-async for engine.py compatibility)
# =============================================================================
def get_user_list_from_session(session_id: str) -> Dict[str, Any]:
    """
    Reads user list saved by user-agent from Redis session.

    Args:
        session_id: The session ID to read from

    Returns:
        Dict containing user_emails, admin_email, domain, count, etc.
    """
    logger.info(f"🔗 [CROSS-AGENT] Reading user-agent data for session: {session_id}")

    data = get_session_data(session_id, "user", "list")

    if data:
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
        logger.warning(f"   ⚠️ No user list found from user-agent")
        return {
            "status": "not_found",
            "message": f"No user list found in session: {session_id}",
            "user_emails": [],
        }


def get_drive_result_from_session(session_id: str) -> Dict[str, Any]:
    """
    Reads drive cleanup results saved by drive-agent from Redis session.
    """
    logger.info(f"🔗 [CROSS-AGENT] Reading drive-agent data for session: {session_id}")

    data = get_session_data(session_id, "drive", "result")

    if data:
        logger.info(f"   ✅ Found drive result")
        return {"status": "success", **data}
    else:
        return {
            "status": "not_found",
            "message": f"No drive result in session: {session_id}",
        }


def get_mail_fetch_result_from_session(session_id: str) -> Dict[str, Any]:
    """
    Reads mail fetch results from mail-agent's session.
    Note: mail-agent uses different key pattern (session:{id}:fetch_result)
    """
    logger.info(
        f"🔗 [CROSS-AGENT] Reading mail-agent fetch result for session: {session_id}"
    )

    # mail-agent uses a different key pattern
    from .session_manager import get_redis_client
    import json

    client = get_redis_client()
    if not client:
        return {"status": "error", "message": "Redis unavailable"}

    # mail-agent's key pattern
    key = f"session:{session_id}:fetch_result"
    try:
        data_str = client.get(key)
        if data_str:
            data = json.loads(data_str)
            logger.info(f"   ✅ Found mail fetch result")
            return {"status": "success", **data}
        return {"status": "not_found", "message": "No mail fetch result found"}
    except Exception as e:
        logger.error(f"   ❌ Error: {e}")
        return {"status": "error", "message": str(e)}


def get_mail_analysis_result_from_session(session_id: str) -> Dict[str, Any]:
    """
    Reads mail analysis results from mail-agent's session.
    """
    logger.info(
        f"🔗 [CROSS-AGENT] Reading mail-agent analysis for session: {session_id}"
    )

    from .session_manager import get_redis_client
    import json

    client = get_redis_client()
    if not client:
        return {"status": "error", "message": "Redis unavailable"}

    key = f"session:{session_id}:analysis_result"
    try:
        data_str = client.get(key)
        if data_str:
            data = json.loads(data_str)
            logger.info(f"   ✅ Found mail analysis result")
            return {"status": "success", **data}
        return {"status": "not_found", "message": "No mail analysis result found"}
    except Exception as e:
        logger.error(f"   ❌ Error: {e}")
        return {"status": "error", "message": str(e)}


def get_workflow_state_from_session(session_id: str) -> Dict[str, Any]:
    """
    Reads workflow state from session.
    """
    logger.info(f"🔗 [CROSS-AGENT] Reading workflow state for session: {session_id}")

    data = get_session_data(session_id, "workflow", "state")

    if data:
        return {"status": "success", **data}
    else:
        return {"status": "not_found", "message": "No workflow state found"}
