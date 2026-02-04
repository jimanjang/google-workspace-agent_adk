"""Session Dashboard API Server - FastAPI Main Application"""

import logging
from typing import Optional
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware

from app.schemas import (
    SessionSummary,
    SessionInfo,
    SessionListResponse,
    AgentFailureRatesResponse,
    RecentErrorsResponse,
)
from app.redis_service import (
    get_session_summary,
    get_session_list,
    get_agent_failure_rates,
    get_recent_errors,
    delete_session,
    delete_all_sessions,
)

# 로깅 설정
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger("session_dashboard")

# FastAPI 앱 생성
app = FastAPI(
    title="Session Dashboard API",
    description="Redis 세션 모니터링 대시보드 API",
    version="1.0.0",
)

# CORS 설정
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",  # Vite dev server
        "http://localhost:3000",  # Alternate dev server
        "http://127.0.0.1:5173",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def root():
    """Health check endpoint"""
    return {"status": "ok", "service": "session-dashboard-server"}


@app.get("/api/sessions/summary", response_model=SessionSummary)
async def sessions_summary():
    """
    전체 세션 상태 요약

    Returns:
        - running: 실행 중인 세션 수
        - stuck: 10분 이상 need_info 상태인 세션 수
        - failed: error/fail 상태인 세션 수
        - completed: 완료된 세션 수
        - total: 전체 세션 수
    """
    return get_session_summary()


@app.get("/api/sessions", response_model=SessionListResponse)
async def sessions_list(
    status: Optional[str] = Query(
        None, description="Filter by status: running, stuck, failed, completed"
    ),
    agent: Optional[str] = Query(None, description="Filter by agent name"),
    limit: int = Query(
        50, ge=1, le=200, description="Maximum number of sessions to return"
    ),
):
    """
    세션 목록 조회 (필터링 지원)

    Query Parameters:
        - status: 상태 필터 (running, stuck, failed, completed)
        - agent: Agent 이름 필터
        - limit: 최대 반환 개수 (기본: 50)
    """
    sessions = get_session_list(
        status_filter=status,
        agent_filter=agent,
        limit=limit,
    )
    return SessionListResponse(sessions=sessions, total=len(sessions))


@app.get("/api/sessions/{session_id}", response_model=SessionInfo)
async def session_detail(session_id: str):
    """
    세션 상세 정보 조회

    Path Parameters:
        - session_id: 세션 ID
    """
    from fastapi import HTTPException
    from app.redis_service import get_session_detail

    session = get_session_detail(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return session


@app.get("/api/agents/failure-rates", response_model=AgentFailureRatesResponse)
async def agent_failure_rates():
    """
    Agent별 실패율 통계

    Returns:
        - agents: Agent별 실패율 목록
    """
    agents = get_agent_failure_rates()
    return AgentFailureRatesResponse(agents=agents)


@app.get("/api/errors/recent", response_model=RecentErrorsResponse)
async def recent_errors(
    limit: int = Query(
        20, ge=1, le=100, description="Maximum number of errors to return"
    ),
):
    """
    최근 에러 메시지 목록

    Query Parameters:
        - limit: 최대 반환 개수 (기본: 20)
    """
    errors = get_recent_errors(limit=limit)
    return RecentErrorsResponse(errors=errors, total=len(errors))


@app.delete("/api/sessions/{session_id}")
async def delete_session_endpoint(session_id: str):
    """
    특정 세션 삭제

    Path Parameters:
        - session_id: 삭제할 세션 ID
    """
    result = delete_session(session_id)
    return result


@app.delete("/api/sessions")
async def delete_all_sessions_endpoint():
    """
    모든 세션 삭제 (주의: 모든 데이터가 삭제됩니다)
    """
    result = delete_all_sessions()
    return result


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8090)
