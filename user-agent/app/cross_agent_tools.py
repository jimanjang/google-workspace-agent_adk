# app/cross_agent_tools.py
"""
Cross-Agent Session Tools for User Agent

Enables reading data from other agents' session storage.
All agents share the same Redis key pattern: session:{session_id}:{agent}:{data_type}
"""
import logging
from typing import Dict, Any
from google.adk.tools import FunctionTool, ToolContext
from app.utils.logging_config import setup_logging, log_context

from .session_manager import (
    extract_session_id,
    get_session_data,
)

setup_logging()
logger = logging.getLogger("cross_agent_tools")


# =============================================================================
# Cross-Agent Read: Drive Agent Results
# =============================================================================
async def get_drive_result_from_drive_agent(
    tool_context: ToolContext,
) -> Dict[str, Any]:
    """
    Reads drive cleanup results saved by drive-agent from Redis session.

    This enables user-agent or orchestrator to access drive-agent's
    results within the same session.
    """
    session_id = extract_session_id(tool_context)

    logger.info(
        "Reading drive-agent data %s", log_context(session_id=session_id, agent="drive")
    )

    data = get_session_data(session_id, "drive", "result")

    if data:
        logger.info("Drive result found %s", log_context(session_id=session_id))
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

    logger.info(
        "Reading workflow state %s",
        log_context(session_id=session_id, agent="workflow"),
    )

    data = get_session_data(session_id, "workflow", "state")

    if data:
        return {"status": "success", **data}
    else:
        return {"status": "not_found", "message": "No workflow state found"}


# =============================================================================
# Tool Registration
# =============================================================================
get_drive_result_from_drive_agent_tool = FunctionTool(
    func=get_drive_result_from_drive_agent
)
get_workflow_state_tool = FunctionTool(func=get_workflow_state)
