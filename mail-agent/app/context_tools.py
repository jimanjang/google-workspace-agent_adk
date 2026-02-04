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

"""Context storage tools using ADK ToolContext for session-based state management."""

import logging
from typing import Any, List, Dict
from google.adk.tools import FunctionTool, ToolContext

logger = logging.getLogger(__name__)


# -------------------------------------------------------------------------
# Context Storage Functions (ToolContext-based)
# -------------------------------------------------------------------------


def save_email_list(tool_context: ToolContext, email_ids: List[str]) -> str:
    if not hasattr(tool_context.session, "state"):
        tool_context.session.state = {}
    tool_context.session.state["target_email_ids"] = email_ids
    logger.debug(
        f"[CTX] save_email_list "
        f"session={getattr(tool_context.session, 'id', None)} "
        f"invocation={tool_context.invocation_id} -> {len(email_ids)} emails"
    )
    return f"✅ Successfully saved {len(email_ids)} email IDs."


def get_email_list(tool_context: ToolContext) -> List[str]:
    email_ids = getattr(
        getattr(tool_context.session, "state", {}), "get", lambda k, d=None: []
    )("target_email_ids", [])
    logger.debug(
        f"[CTX] get_email_list "
        f"session={getattr(tool_context.session, 'id', None)} -> {len(email_ids)} emails"
    )
    return email_ids


def save_analysis_results(
    tool_context: ToolContext, results: List[Dict[str, Any]]
) -> str:
    """
    Saves analysis results to session memory.

    Args:
        tool_context: ADK tool context (automatically injected)
        results: List of analysis result dictionaries

    Returns:
        Success message
    """
    if not hasattr(tool_context.session, "state"):
        tool_context.session.state = {}

    tool_context.session.state["analysis_results"] = results
    logger.debug(f"save_analysis_results: saved {len(results)} results")
    return f"✅ Saved {len(results)} analysis results."


def get_analysis_results(tool_context: ToolContext) -> List[Dict[str, Any]]:
    """
    Retrieves analysis results from session memory.

    Args:
        tool_context: ADK tool context (automatically injected)

    Returns:
        List of analysis result dictionaries
    """
    if not hasattr(tool_context.session, "state"):
        return []

    results = tool_context.session.state.get("analysis_results", [])
    logger.debug(f"get_analysis_results: retrieved {len(results)} results")
    return results


# -------------------------------------------------------------------------
# Export FunctionTools for use in agents
# -------------------------------------------------------------------------

save_email_tool = FunctionTool(func=save_email_list)
get_email_tool = FunctionTool(func=get_email_list)
save_analysis_tool = FunctionTool(func=save_analysis_results)
get_analysis_tool = FunctionTool(func=get_analysis_results)
