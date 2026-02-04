"""Pydantic models for Session Dashboard API"""

from datetime import datetime
from typing import Optional, List, Dict, Any
from pydantic import BaseModel


class SessionSummary(BaseModel):
    """전체 세션 상태 요약"""

    running: int = 0
    stuck: int = 0
    failed: int = 0
    completed: int = 0
    total: int = 0


class SessionInfo(BaseModel):
    """개별 세션 정보"""

    session_id: str
    status: str
    agent: str
    message: Optional[str] = None
    updated_at: Optional[datetime] = None
    is_stuck: bool = False
    raw_data: Optional[Dict[str, Any]] = None


class SessionListResponse(BaseModel):
    """세션 목록 응답"""

    sessions: List[SessionInfo]
    total: int


class AgentFailureRate(BaseModel):
    """Agent별 실패율"""

    agent_name: str
    total_sessions: int
    failed_sessions: int
    failure_rate: float  # 0.0 ~ 1.0


class AgentFailureRatesResponse(BaseModel):
    """Agent 실패율 목록 응답"""

    agents: List[AgentFailureRate]


class RecentError(BaseModel):
    """최근 에러 정보"""

    session_id: str
    agent: str
    message: str
    timestamp: Optional[datetime] = None


class RecentErrorsResponse(BaseModel):
    """최근 에러 목록 응답"""

    errors: List[RecentError]
    total: int
