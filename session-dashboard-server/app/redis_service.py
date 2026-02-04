"""Redis service for scanning and analyzing session data"""

import os
import sys
import json
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Any

# Add project root to sys.path for shared module import
_project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

# Import shared Redis configuration (supports AUTH for GCP Memorystore)
from shared.redis_config import get_redis_client

from app.schemas import (
    SessionSummary,
    SessionInfo,
    AgentFailureRate,
    RecentError,
)

logger = logging.getLogger("redis_service")
logger.setLevel(logging.INFO)

# 환경 변수
STUCK_THRESHOLD_MINUTES = int(os.getenv("STUCK_THRESHOLD_MINUTES", "10"))


def parse_datetime(dt_str: Optional[str]) -> Optional[datetime]:
    """ISO 형식 datetime 문자열 파싱"""
    if not dt_str:
        return None
    try:
        # Handle ISO format with/without timezone
        if dt_str.endswith("Z"):
            dt_str = dt_str[:-1] + "+00:00"
        return datetime.fromisoformat(dt_str)
    except ValueError:
        return None


def is_stuck(status: str, updated_at: Optional[datetime]) -> bool:
    """세션이 Stuck 상태인지 확인"""
    if status != "need_info":
        return False
    if not updated_at:
        return False
    threshold = datetime.utcnow() - timedelta(minutes=STUCK_THRESHOLD_MINUTES)
    return updated_at < threshold


def scan_all_sessions() -> List[Dict[str, Any]]:
    """Redis에서 모든 세션 데이터 스캔"""
    client = get_redis_client()
    if not client:
        return []

    sessions = []
    # session:{session_id}:{agent}:{data_type} 패턴으로 스캔
    cursor = 0
    session_keys: Dict[str, Dict[str, Any]] = {}

    while True:
        cursor, keys = client.scan(cursor, match="session:*", count=100)
        for key in keys:
            try:
                parts = key.split(":")
                if len(parts) >= 4:
                    session_id = parts[1]
                    agent = parts[2]
                    data_type = parts[3]

                    # workflow:result 만 우선 추적 (상태 파악용)
                    if agent == "workflow" and data_type == "result":
                        raw_data = client.get(key)
                        if raw_data:
                            data = json.loads(raw_data)
                            session_keys[session_id] = {
                                "session_id": session_id,
                                "data": data,
                                "key": key,
                            }
            except Exception as e:
                logger.warning(f"Failed to parse key {key}: {e}")

        if cursor == 0:
            break

    # 세션 정보 정리
    for session_id, info in session_keys.items():
        data = info["data"]
        status = data.get("status", "unknown")
        updated_at = parse_datetime(data.get("_updated_at"))
        last_agent = data.get("last_agent", "")
        message = data.get("message", "")

        # Plan에서 agent 찾기
        if not last_agent:
            plan = data.get("plan", {})
            steps = plan.get("steps", [])
            if steps:
                last_agent = steps[-1].get("agent", "unknown")

        sessions.append(
            {
                "session_id": session_id,
                "status": status,
                "agent": last_agent,
                "message": message,
                "updated_at": updated_at,
                "is_stuck": is_stuck(status, updated_at),
                "raw_data": data,
            }
        )

    return sessions


def get_session_detail(session_id: str) -> Optional[SessionInfo]:
    """특정 세션의 상세 정보 반환"""
    client = get_redis_client()
    if not client:
        return None

    # session:{session_id}:workflow:result 키 찾기
    key = f"session:{session_id}:workflow:result"
    raw_data = client.get(key)

    if not raw_data:
        # workflow:result가 없으면 다른 키라도 찾아볼 수 있지만,
        # 현재 구조상 workflow:result가 메인임.
        # 혹시 모르니 scan으로 찾아볼 수도 있음.
        return None

    try:
        data = json.loads(raw_data)
        status = data.get("status", "unknown")
        updated_at = parse_datetime(data.get("_updated_at"))
        last_agent = data.get("last_agent", "")
        message = data.get("message", "")

        if not last_agent:
            plan = data.get("plan", {})
            steps = plan.get("steps", [])
            if steps:
                last_agent = steps[-1].get("agent", "unknown")

        return SessionInfo(
            session_id=session_id,
            status=status,
            agent=last_agent,
            message=message,
            updated_at=updated_at,
            is_stuck=is_stuck(status, updated_at),
            raw_data=data,
        )
    except Exception as e:
        logger.error(f"Failed to parse session detail {session_id}: {e}")
        return None


def get_session_summary() -> SessionSummary:
    """전체 세션 상태 요약 반환"""
    sessions = scan_all_sessions()

    summary = SessionSummary()
    for session in sessions:
        status = session["status"]
        is_stuck_session = session["is_stuck"]

        if is_stuck_session:
            summary.stuck += 1
        elif status == "running":
            summary.running += 1
        elif status in ["error", "fail"]:
            summary.failed += 1
        elif status == "completed":
            summary.completed += 1

    summary.total = len(sessions)
    return summary


def get_session_list(
    status_filter: Optional[str] = None,
    agent_filter: Optional[str] = None,
    limit: int = 50,
) -> List[SessionInfo]:
    """필터링된 세션 목록 반환"""
    sessions = scan_all_sessions()

    # 필터링
    if status_filter:
        if status_filter == "stuck":
            sessions = [s for s in sessions if s["is_stuck"]]
        else:
            sessions = [s for s in sessions if s["status"] == status_filter]

    if agent_filter:
        sessions = [s for s in sessions if s["agent"] == agent_filter]

    # 최신순 정렬
    sessions.sort(key=lambda x: x["updated_at"] or datetime.min, reverse=True)

    # Limit 적용
    sessions = sessions[:limit]

    return [
        SessionInfo(
            session_id=s["session_id"],
            status=s["status"],
            agent=s["agent"],
            message=s["message"],
            updated_at=s["updated_at"],
            is_stuck=s["is_stuck"],
        )
        for s in sessions
    ]


def get_agent_failure_rates() -> List[AgentFailureRate]:
    """Agent별 실패율 계산"""
    sessions = scan_all_sessions()

    agent_stats: Dict[str, Dict[str, int]] = {}

    for session in sessions:
        agent = session["agent"]
        if not agent:
            continue

        if agent not in agent_stats:
            agent_stats[agent] = {"total": 0, "failed": 0}

        agent_stats[agent]["total"] += 1
        if session["status"] in ["error", "fail"]:
            agent_stats[agent]["failed"] += 1

    return [
        AgentFailureRate(
            agent_name=agent,
            total_sessions=stats["total"],
            failed_sessions=stats["failed"],
            failure_rate=(
                stats["failed"] / stats["total"] if stats["total"] > 0 else 0.0
            ),
        )
        for agent, stats in sorted(agent_stats.items())
    ]


def get_recent_errors(limit: int = 20) -> List[RecentError]:
    """최근 에러 메시지 목록 반환"""
    sessions = scan_all_sessions()

    # 실패 상태인 세션만 필터링
    error_sessions = [s for s in sessions if s["status"] in ["error", "fail"]]

    # 최신순 정렬
    error_sessions.sort(key=lambda x: x["updated_at"] or datetime.min, reverse=True)

    # Limit 적용
    error_sessions = error_sessions[:limit]

    return [
        RecentError(
            session_id=s["session_id"],
            agent=s["agent"],
            message=s["message"] or "No message",
            timestamp=s["updated_at"],
        )
        for s in error_sessions
    ]


def delete_session(session_id: str) -> Dict[str, Any]:
    """세션과 관련된 모든 Redis 키 삭제"""
    client = get_redis_client()
    if not client:
        return {"success": False, "error": "Redis unavailable", "deleted_keys": 0}

    try:
        # session:{session_id}:* 패턴의 모든 키 찾기
        pattern = f"session:{session_id}:*"
        cursor = 0
        keys_to_delete = []

        while True:
            cursor, keys = client.scan(cursor, match=pattern, count=100)
            keys_to_delete.extend(keys)
            if cursor == 0:
                break

        if not keys_to_delete:
            return {"success": False, "error": "Session not found", "deleted_keys": 0}

        # 모든 키 삭제
        deleted_count = client.delete(*keys_to_delete)
        logger.info(f"🗑️ Deleted session {session_id}: {deleted_count} keys")

        return {
            "success": True,
            "session_id": session_id,
            "deleted_keys": deleted_count,
        }

    except Exception as e:
        logger.error(f"❌ Failed to delete session {session_id}: {e}")
        return {"success": False, "error": str(e), "deleted_keys": 0}


def delete_all_sessions() -> Dict[str, Any]:
    """모든 세션 삭제 (주의: 데이터 손실)"""
    client = get_redis_client()
    if not client:
        return {"success": False, "error": "Redis unavailable", "deleted_keys": 0}

    try:
        # session:* 패턴의 모든 키 찾기
        cursor = 0
        keys_to_delete = []

        while True:
            cursor, keys = client.scan(cursor, match="session:*", count=100)
            keys_to_delete.extend(keys)
            if cursor == 0:
                break

        if not keys_to_delete:
            return {
                "success": True,
                "deleted_keys": 0,
                "message": "No sessions to delete",
            }

        # 모든 키 삭제
        deleted_count = client.delete(*keys_to_delete)
        logger.info(f"🗑️ Deleted all sessions: {deleted_count} keys")

        return {
            "success": True,
            "deleted_keys": deleted_count,
        }

    except Exception as e:
        logger.error(f"❌ Failed to delete all sessions: {e}")
        return {"success": False, "error": str(e), "deleted_keys": 0}
