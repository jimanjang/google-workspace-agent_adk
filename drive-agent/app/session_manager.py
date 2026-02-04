# app/session_manager.py
"""
Cross-Agent Redis Session Manager

Provides shared session functionality for all agents.
Key pattern: session:{session_id}:{agent}:{data_type}
"""
import os
import sys
import json
import logging
from datetime import datetime
from typing import Optional, Any, Dict, List
from google.adk.tools import ToolContext

# Add project root to sys.path for shared module import
# Works in both local development and production (Docker)
_project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

# Import shared Redis configuration (supports AUTH for GCP Memorystore)
from shared.redis_config import get_redis_client, SESSION_TTL, WORKFLOW_TTL

logger = logging.getLogger("session_manager")
logger.setLevel(logging.INFO)


# =============================================================================
# Session ID Extraction
# =============================================================================
def extract_session_id(tool_context: ToolContext) -> str:
    """
    Extract session_id from ToolContext.
    Supports both new format [SYSTEM:SESSION_ID=xxx] and legacy __session_id:xxx
    """
    try:
        for part in getattr(tool_context.user_content, "parts", []):
            text = getattr(part, "text", "")
            if isinstance(text, str):
                # New format: [SYSTEM:SESSION_ID=xxx]
                if "[SYSTEM:SESSION_ID=" in text:
                    start = text.find("[SYSTEM:SESSION_ID=") + len(
                        "[SYSTEM:SESSION_ID="
                    )
                    end = text.find("]", start)
                    if end > start:
                        sid = text[start:end].strip()
                        logger.info(f"🔍 Extracted session_id (new format): {sid}")
                        return sid
                # Legacy format: __session_id:xxx
                elif "__session_id:" in text:
                    sid = text.split("__session_id:")[1].strip().split()[0]
                    logger.info(f"🔍 Extracted session_id (legacy format): {sid}")
                    return sid
    except Exception as e:
        logger.warning(f"⚠️ Failed to extract session_id: {e}")

    logger.warning("⚠️ session_id not found, using 'default_session'")
    return "default_session"


# =============================================================================
# Core Session Operations
# =============================================================================
def save_session_data(
    session_id: str,
    agent: str,
    data_type: str,
    data: Dict[str, Any],
    ttl: int = SESSION_TTL,
) -> bool:
    """
    Save data to Redis session store.

    Args:
        session_id: Client session identifier
        agent: Agent namespace (user, drive, mail, workflow)
        data_type: Data type within namespace (list, result, state, etc.)
        data: Dictionary data to store
        ttl: Time to live in seconds

    Returns:
        True if saved successfully, False otherwise
    """
    client = get_redis_client()
    if not client:
        logger.error("❌ Redis client unavailable")
        return False

    key = f"session:{session_id}:{agent}:{data_type}"
    data["_saved_at"] = datetime.utcnow().isoformat()
    data["_session_id"] = session_id

    try:
        client.setex(key, ttl, json.dumps(data, ensure_ascii=False))
        logger.info(f"📥 Saved to Redis: {key} (TTL: {ttl}s)")
        return True
    except Exception as e:
        logger.error(f"❌ Redis save failed: {key} - {e}")
        return False


def get_session_data(
    session_id: str, agent: str, data_type: str
) -> Optional[Dict[str, Any]]:
    """
    Retrieve data from Redis session store.

    Args:
        session_id: Client session identifier
        agent: Agent namespace
        data_type: Data type within namespace

    Returns:
        Dictionary data if found, None otherwise
    """
    client = get_redis_client()
    if not client:
        logger.error("❌ Redis client unavailable")
        return None

    key = f"session:{session_id}:{agent}:{data_type}"

    try:
        data_str = client.get(key)
        if data_str:
            logger.info(f"📤 Loaded from Redis: {key}")
            return json.loads(data_str)
        logger.warning(f"⚠️ Key not found: {key}")
        return None
    except Exception as e:
        logger.error(f"❌ Redis load failed: {key} - {e}")
        return None


def delete_session_data(session_id: str, agent: str, data_type: str) -> bool:
    """Delete specific session data."""
    client = get_redis_client()
    if not client:
        return False

    key = f"session:{session_id}:{agent}:{data_type}"
    try:
        client.delete(key)
        logger.info(f"🗑️ Deleted: {key}")
        return True
    except Exception as e:
        logger.error(f"❌ Delete failed: {key} - {e}")
        return False


def get_all_session_keys(session_id: str) -> List[str]:
    """Get all keys for a session (for debugging/cleanup)."""
    client = get_redis_client()
    if not client:
        return []

    pattern = f"session:{session_id}:*"
    try:
        return list(client.scan_iter(match=pattern))
    except Exception as e:
        logger.error(f"❌ Scan failed: {pattern} - {e}")
        return []


# =============================================================================
# Convenience Functions for Specific Agents
# =============================================================================


# --- Drive Agent ---
def save_drive_result(
    session_id: str,
    admin_email: str,
    target_users: List[str],
    total_permissions_removed: int,
    total_errors: int,
    per_user_results: List[Dict],
) -> bool:
    """Save drive cleanup result to session."""
    return save_session_data(
        session_id=session_id,
        agent="drive",
        data_type="result",
        data={
            "admin_email": admin_email,
            "target_users": target_users,
            "total_permissions_removed": total_permissions_removed,
            "total_errors": total_errors,
            "per_user_results": per_user_results,
        },
    )


def get_drive_result(session_id: str) -> Optional[Dict]:
    """Get drive result from session."""
    return get_session_data(session_id, "drive", "result")
