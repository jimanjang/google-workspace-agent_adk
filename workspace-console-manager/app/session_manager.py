import os
import sys
import json
import logging
import time
from datetime import datetime
from typing import Optional, Any, Dict, List

# Add project root to sys.path for shared module import
_project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

# Import shared Redis configuration (supports AUTH for GCP Memorystore)
from shared.redis_config import get_redis_client, SESSION_TTL

# 로깅 설정
logger = logging.getLogger("session_manager")
logger.setLevel(logging.INFO)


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
    client = get_redis_client()
    if not client:
        return False

    key = f"session:{session_id}:{agent}:{data_type}"

    # Ensure data is a dict before modifying
    if not isinstance(data, dict):
        logger.warning(f"⚠️ save_session_data received non-dict data: {type(data)}")
        data = {"value": data}  # Wrap non-dict in a dict

    data["_updated_at"] = datetime.utcnow().isoformat()

    try:
        client.setex(key, ttl, json.dumps(data, ensure_ascii=False))
        return True
    except Exception as e:
        logger.error(f"❌ Save failed: {key} - {e}")
        return False


def get_session_data(session_id: str, agent: str, data_type: str) -> Optional[Dict]:
    client = get_redis_client()
    if not client:
        return None

    key = f"session:{session_id}:{agent}:{data_type}"
    try:
        raw = client.get(key)
        return json.loads(raw) if raw else None
    except Exception as e:
        logger.error(f"❌ Load failed: {key} - {e}")
        return None


def get_cached_agents(session_id: str) -> List[str]:
    """
    세션에 캐시된 에이전트 목록 반환 (범용)

    Redis 키 패턴: session:{session_id}:{agent}:{data_type}

    Returns:
        캐시된 에이전트 이름 리스트 (예: ["user", "drive"])
    """
    client = get_redis_client()
    if not client:
        return []

    try:
        # 패턴 매칭으로 모든 캐시된 에이전트 찾기
        pattern = f"session:{session_id}:*"
        keys = client.keys(pattern)

        # 에이전트 이름 추출 (session:xxx:agent:type → agent)
        agents = set()
        for key in keys:
            parts = key.split(":")
            if len(parts) >= 3:
                agent = parts[2]
                # workflow 메타데이터는 제외
                if agent not in ["workflow"]:
                    agents.add(agent)

        cached_list = list(agents)
        if cached_list:
            logger.info(f"📦 Cached agents for session {session_id}: {cached_list}")
        return cached_list

    except Exception as e:
        logger.error(f"❌ Failed to get cached agents: {e}")
        return []


# =============================================================================
# Safety & Helpers
# =============================================================================
def check_kill_switch():
    """시스템 전체 긴급 정지 스위치 확인"""
    client = get_redis_client()
    if client and client.get("system:workflow:disabled"):
        raise RuntimeError("⛔ 시스템 점검 중입니다. (Kill Switch Active)")


def require_approval(node: dict, state: dict):
    """(확장용) 승인 플로우 체크"""
    if node.get("mode") == "mutate" and not state.get("approved"):
        # 실제 구현 시에는 여기서 대기 상태로 빠지거나 예외 처리
        pass
