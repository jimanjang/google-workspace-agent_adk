# app/session_tools.py
import os
import sys
import json
import logging
from google.adk.tools import FunctionTool, ToolContext
from pydantic import BaseModel
from typing import List, Dict, Any

# Add project root to sys.path for shared module import
_project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

# Import shared Redis configuration (supports AUTH for GCP Memorystore)
from shared.redis_config import get_redis_client, SESSION_TTL

# 로거 설정
logger = logging.getLogger("session_tools")
logger.setLevel(logging.INFO)

# Get Redis client (lazy initialization, supports AUTH)
redis_client = None


def _get_client():
    """Get Redis client with lazy initialization."""
    global redis_client
    if redis_client is None:
        redis_client = get_redis_client()
    return redis_client


class FetchResult(BaseModel):
    user_email: str
    emails: List[Dict[str, Any]]
    email_ids: List[str]


# ----------------------------------------
# Helper: Get client session id
# ----------------------------------------
def extract_client_session_id(tool_context: ToolContext) -> str:
    """
    Extracts session ID robustly to ensure data isolation.
    Supports multiple formats:
    - New format: [SYSTEM:SESSION_ID=xxx]
    - Old format: __session_id:xxx
    """
    for part in getattr(tool_context.user_content, "parts", []):
        text = getattr(part, "text", "")
        if not isinstance(text, str):
            continue

        # New format: [SYSTEM:SESSION_ID=xxx]
        if "[SYSTEM:SESSION_ID=" in text:
            try:
                start = text.index("[SYSTEM:SESSION_ID=") + len("[SYSTEM:SESSION_ID=")
                end = text.index("]", start)
                sid = text[start:end].strip()
                logger.info(f"🔍 Extracted session_id (new format): {sid}")
                return sid
            except ValueError:
                pass

        # Old format: __session_id:xxx
        if "__session_id:" in text:
            sid = text.split("__session_id:")[1].strip().split()[0]
            logger.info(f"🔍 Extracted session_id (old format): {sid}")
            return sid

    logger.warning(
        "⚠️ Could not find session_id. Using 'default_session'. Data collision may occur."
    )

    return "default_session"


# ----------------------------------------
# Tool: Save Fetch Result (Redis)
# ----------------------------------------
async def save_fetch_result(tool_context: ToolContext, fetch_data: dict):
    """
    Saves fetch result to Redis session.

    Args:
        fetch_data: Dict containing:
            - user_email: str
            - emails: List[Dict]
            - email_ids: List[str]

    Example:
        {"user_email": "user@example.com", "emails": [...], "email_ids": ["id1", "id2"]}
    """
    session_id = extract_client_session_id(tool_context)
    key = f"session:{session_id}:fetch_result"

    logger.info(f"📥 [SAVE] Fetch Result | Session: {session_id}")
    logger.info(f"   └ Data: {fetch_data}")

    # Dict를 직접 받으므로 JSON 파싱 불필요, Pydantic 검증만 수행
    try:
        # dict 또는 str 모두 처리 (하위 호환성)
        if isinstance(fetch_data, str):
            fetch_dict = json.loads(fetch_data)
        else:
            fetch_dict = fetch_data

        validated_data = FetchResult(**fetch_dict)
    except Exception as e:
        logger.error(f"   ❌ Invalid fetch_data format: {e}")
        return {"status": "error", "message": f"Invalid fetch_data format: {e}"}

    logger.info(f"📥 [SAVE] Fetch Result | Session: {session_id}")
    logger.info(f"   └ Count: {len(validated_data.email_ids)} emails")

    client = _get_client()
    if not client:
        return {"status": "error", "message": "Redis unavailable"}

    try:
        # Pydantic model to dict -> JSON string
        data_str = json.dumps(validated_data.dict())
        client.setex(key, SESSION_TTL, data_str)
        logger.info(f"   ✅ Saved to Redis key: {key}")
        return {
            "status": "saved",
            "session_id": session_id,
            "count": len(validated_data.email_ids),
        }

    except Exception as e:
        logger.error(f"   ❌ Redis Write Error: {e}")
        return {"status": "error", "message": str(e)}


# ----------------------------------------
# Tool: Get Fetch Result (Redis)
# ----------------------------------------
async def get_fetch_result(tool_context: ToolContext):
    session_id = extract_client_session_id(tool_context)
    key = f"session:{session_id}:fetch_result"

    logger.info(f"📤 [LOAD] Fetch Result | Session: {session_id}")

    client = _get_client()
    if not client:
        return {"error": "Redis unavailable", "emails": [], "email_ids": []}

    try:
        data_str = client.get(key)
        if not data_str:
            logger.warning(f"   ⚠️ No data found for key: {key}")
            return {"status": "empty", "emails": [], "email_ids": []}

        data = json.loads(data_str)
        logger.info(f"   ✅ Loaded {len(data.get('email_ids', []))} emails")
        return data

    except Exception as e:
        logger.error(f"   ❌ Redis Read Error: {e}")
        return {"status": "error", "message": str(e)}


from pydantic import BaseModel, Field


# ----------------------------------------
# NEW: Analysis Result Models (Strict Structure)
# ----------------------------------------
class AnalysisItem(BaseModel):
    email_id: str
    subject: str = "Unknown Subject"  # Default value
    risk_level: str = "UNKNOWN"
    final_verdict: str = "UNKNOWN"
    all_findings: List[str] = Field(default_factory=list)  # Findings 리스트


class AnalysisResult(BaseModel):
    analysis_results: List[AnalysisItem]


# ----------------------------------------
# Tool: Save Analysis Result (Updated)
# ----------------------------------------
async def save_analysis_result(tool_context: ToolContext, result_data: dict):
    """
    Saves the list of analysis results with strict schema validation.

    Args:
        result_data: Dict containing:
            - analysis_results: List of analysis items with email_id, subject, risk_level, etc.

    Example:
        {"analysis_results": [{"email_id": "123", "subject": "Test", "risk_level": "HIGH", "final_verdict": "SPAM", "all_findings": []}]}
    """
    session_id = extract_client_session_id(tool_context)
    key = f"session:{session_id}:analysis_result"

    # Dict를 직접 받으므로 JSON 파싱 불필요 (하위 호환성 유지)
    try:
        if isinstance(result_data, str):
            result_dict = json.loads(result_data)
        else:
            result_dict = result_data

        validated_data = AnalysisResult(**result_dict)
    except Exception as e:
        logger.error(f"   ❌ Invalid result_data format: {e}")
        return {"status": "error", "message": f"Invalid result_data format: {e}"}

    items = validated_data.analysis_results

    logger.info(f"📥 [SAVE] Analysis Result | Session: {session_id}")
    logger.info(f"   └ Count: {len(items)} items")

    client = _get_client()
    if not client:
        return {"status": "error", "message": "Redis unavailable"}

    try:
        # Pydantic Model -> Dict -> JSON
        data_dict = validated_data.dict()
        data_str = json.dumps(data_dict)

        client.setex(key, SESSION_TTL, data_str)
        logger.info(f"   ✅ Saved analysis results to Redis")

        return {"status": "saved", "session_id": session_id, "count": len(items)}

    except Exception as e:
        logger.error(f"   ❌ Redis Write Error: {e}")
        return {"status": "error", "message": str(e)}


# ----------------------------------------
# Tool: Get Analysis Result (Updated)
# ----------------------------------------
async def get_analysis_result(tool_context: ToolContext):
    session_id = extract_client_session_id(tool_context)
    key = f"session:{session_id}:analysis_result"

    logger.info(f"📤 [LOAD] Analysis Result | Session: {session_id}")

    client = _get_client()
    if not client:
        return {"status": "error", "message": "Redis unavailable"}

    try:
        data_str = client.get(key)
        if not data_str:
            return {"status": "empty", "analysis_results": []}

        data = json.loads(data_str)

        # 로깅용 요약
        results = data.get("analysis_results", [])
        high_risk = sum(1 for r in results if r.get("risk_level") == "HIGH")
        logger.info(f"   ✅ Loaded {len(results)} items (High Risk: {high_risk})")

        return data

    except Exception as e:
        logger.error(f"   ❌ Redis Read Error: {e}")
        return {"status": "error", "message": str(e)}


# ----------------------------------------
# NEW: Search Params Model
# ----------------------------------------
class SearchParams(BaseModel):
    start_date: str
    end_date: str
    domain: str
    user_email: str


# ----------------------------------------
# Tool: Save Search Params (Redis)
# ----------------------------------------
async def save_search_params(tool_context: ToolContext, params: dict):
    """
    Saves search parameters to Redis session.

    Args:
        params: Dict containing:
            - start_date: str (YYYY-MM-DD)
            - end_date: str (YYYY-MM-DD)
            - domain: str
            - user_email: str

    Example:
        {"start_date": "2025-12-01", "end_date": "2025-12-20", "domain": "example.com", "user_email": "user@example.com"}
    """
    session_id = extract_client_session_id(tool_context)
    key = f"session:{session_id}:search_params"

    # Dict를 직접 받으므로 JSON 파싱 불필요 (하위 호환성 유지)
    try:
        if isinstance(params, str):
            params_dict = json.loads(params)
        else:
            params_dict = params

        validated_params = SearchParams(**params_dict)
    except Exception as e:
        logger.error(f"   ❌ Invalid params format: {e}")
        return {"status": "error", "message": f"Invalid params format: {e}"}

    logger.info(f"📥 [SAVE] Search Params | Session: {session_id}")
    logger.info(
        f"   └ Date: {validated_params.start_date} ~ {validated_params.end_date} | Domain: {validated_params.domain} | User: {validated_params.user_email}"
    )

    client = _get_client()
    if not client:
        return {"status": "error", "message": "Redis unavailable"}

    try:
        # Pydantic -> Dict -> JSON String
        data_str = json.dumps(validated_params.dict())
        client.setex(key, SESSION_TTL, data_str)

        logger.info(f"   ✅ Saved search params to Redis")
        return {
            "status": "saved",
            "session_id": session_id,
            "params": validated_params.dict(),
        }

    except Exception as e:
        logger.error(f"   ❌ Redis Write Error: {e}")
        return {"status": "error", "message": str(e)}


# ----------------------------------------
# Tool: Get Search Params (Redis)
# ----------------------------------------
async def get_search_params(tool_context: ToolContext):
    """
    Retrieves stored search parameters from Redis session.
    """
    session_id = extract_client_session_id(tool_context)
    key = f"session:{session_id}:search_params"

    logger.info(f"📤 [LOAD] Search Params | Session: {session_id}")

    client = _get_client()
    if not client:
        return {"status": "error", "message": "Redis unavailable"}

    try:
        data_str = client.get(key)
        if not data_str:
            logger.warning(f"   ⚠️ No search params found for key: {key}")
            return {"status": "empty"}

        data = json.loads(data_str)
        logger.info(f"   ✅ Loaded params: {data}")
        return data

    except Exception as e:
        logger.error(f"   ❌ Redis Read Error: {e}")
        return {"status": "error", "message": str(e)}


# Tool Registration
save_fetch_result_tool = FunctionTool(func=save_fetch_result)
get_fetch_result_tool = FunctionTool(func=get_fetch_result)
save_analysis_result_tool = FunctionTool(func=save_analysis_result)
get_analysis_result_tool = FunctionTool(func=get_analysis_result)
save_search_params_tool = FunctionTool(func=save_search_params)
get_search_params_tool = FunctionTool(func=get_search_params)
