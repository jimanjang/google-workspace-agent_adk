"""
Real E2E Tests - 실제 서버와 통신하여 테스트

이 테스트는 mocking 없이 실제 실행 중인 서버와 통신합니다.
테스트 실행 전 모든 서버가 실행 중이어야 합니다:
- Workspace Manager: localhost:8000
- User Agent: localhost:8001
- Mail Agent: localhost:8002
- Drive Agent: localhost:8003

Usage:
    pytest tests/test_e2e_real.py -v -s
    pytest tests/test_e2e_real.py::test_user_agent_find_all -v -s
"""

import pytest
import httpx
import json
import asyncio
from typing import List, Dict, Any
from datetime import datetime

# =============================================================================
# Configuration
# =============================================================================
WORKSPACE_URL = "http://localhost:8000"
USER_AGENT_URL = "http://localhost:8001"
MAIL_AGENT_URL = "http://localhost:8002"
DRIVE_AGENT_URL = "http://localhost:8003"

# Test configuration - 실제 환경에 맞게 수정하세요
TEST_ADMIN_EMAIL = "dev.test@beta.netkillersoft.com"
TEST_TARGET_USER = "aron.kim@beta.netkillersoft.com"
TEST_DOMAIN = "beta.netkillersoft.com"

# Timeout settings
REQUEST_TIMEOUT = 180.0  # seconds (increased for large domain queries)
REQUEST_TIMEOUT_LONG = 600.0  # seconds for "find all users" type queries


# =============================================================================
# Helper Functions
# =============================================================================
async def stream_workflow(
    session_id: str,
    query: str,
    base_url: str = WORKSPACE_URL,
    timeout: float = REQUEST_TIMEOUT,
) -> List[Dict[str, Any]]:
    """
    SSE 스트리밍 엔드포인트에 요청을 보내고 모든 이벤트를 수집합니다.
    """
    events = []

    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream(
            "POST",
            f"{base_url}/api/workflow/stream",
            json={"session_id": session_id, "query": query},
        ) as response:
            response.raise_for_status()

            async for line in response.aiter_lines():
                if line.startswith("data: "):
                    data = line[6:]  # Remove "data: " prefix

                    if data == "[DONE]":
                        break

                    try:
                        event = json.loads(data)
                        events.append(event)
                        print(
                            f"📨 Event: {event.get('type', 'unknown')} - {json.dumps(event, ensure_ascii=False)[:200]}"
                        )
                    except json.JSONDecodeError:
                        print(f"⚠️ Failed to parse: {data}")

    return events


def generate_session_id(prefix: str = "test") -> str:
    """고유한 세션 ID 생성"""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{prefix}_{timestamp}"


def find_event_by_type(events: List[Dict], event_type: str) -> Dict | None:
    """특정 타입의 이벤트 찾기"""
    for event in events:
        if event.get("type") == event_type:
            return event
    return None


def get_agent_results(events: List[Dict]) -> List[Dict]:
    """에이전트 결과 이벤트만 추출 (step_complete 또는 step_result)"""
    return [e for e in events if e.get("type") in ["step_result", "step_complete"]]


def is_workflow_successful(events: List[Dict]) -> bool:
    """워크플로우가 성공적으로 완료되었는지 확인"""
    for event in events:
        if event.get("type") == "workflow_complete":
            return True
        if event.get("type") == "step_complete" and event.get("status") == "success":
            return True
    return False


def get_workflow_status(events: List[Dict]) -> str:
    """워크플로우 상태 반환: success, need_info, error, unknown"""
    for event in reversed(events):
        if event.get("type") == "workflow_complete":
            return "success"
        if event.get("type") == "step_stopped":
            return event.get("status", "stopped")
        if event.get("type") == "error":
            return "error"
    return "unknown"


# =============================================================================
# Server Health Check
# =============================================================================
@pytest.fixture(scope="session")
def check_servers():
    """서버 실행 여부 확인"""

    async def _check():
        servers = {
            "Workspace Manager": WORKSPACE_URL,
            "User Agent": USER_AGENT_URL,
            "Mail Agent": MAIL_AGENT_URL,
            "Drive Agent": DRIVE_AGENT_URL,
        }

        async with httpx.AsyncClient(timeout=5.0) as client:
            for name, url in servers.items():
                try:
                    # A2A agent card endpoint or health check
                    response = await client.get(f"{url}/.well-known/agent.json")
                    if response.status_code == 200:
                        print(f"✅ {name} is running at {url}")
                    else:
                        print(f"⚠️ {name} returned status {response.status_code}")
                except httpx.ConnectError:
                    print(f"❌ {name} is NOT running at {url}")
                except Exception as e:
                    print(f"⚠️ {name} check failed: {e}")

    asyncio.get_event_loop().run_until_complete(_check())


# =============================================================================
# 1. User Agent Tests
# =============================================================================
@pytest.mark.asyncio
@pytest.mark.slow  # This test can take a long time for large domains
async def test_user_agent_find_all():
    """U-01: 도메인의 모든 사용자 조회 (대용량 도메인에서는 시간이 오래 걸릴 수 있음)"""
    session_id = generate_session_id("u01")
    query = (
        f"Find all users in the domain {TEST_DOMAIN}. admin_email: {TEST_ADMIN_EMAIL}"
    )

    print(f"\n🔍 Query: {query}")
    # Use longer timeout for this query
    events = await stream_workflow(session_id, query, timeout=REQUEST_TIMEOUT_LONG)

    # Assertions
    assert len(events) > 0, "No events received"

    # Check workflow status
    status = get_workflow_status(events)
    print(f"\n📊 Workflow Status: {status}")

    # Accept success or need_info (agent may ask for clarification)
    assert status in ["success", "need_info"], f"Unexpected workflow status: {status}"

    if status == "success":
        # Check results
        results = get_agent_results(events)
        print(f"📊 Results: {len(results)} step(s) completed")
        for result in results:
            print(
                f"  - Agent: {result.get('agent')}, Output: {json.dumps(result.get('output', {}), ensure_ascii=False)[:200]}"
            )


@pytest.mark.asyncio
async def test_user_agent_find_suspended():
    """U-02: 정지된 사용자 조회"""
    session_id = generate_session_id("u02")
    query = f"Find all suspended users. admin_email: {TEST_ADMIN_EMAIL}"

    print(f"\n🔍 Query: {query}")
    events = await stream_workflow(session_id, query)

    assert len(events) > 0, "No events received"

    results = get_agent_results(events)
    if results:
        for result in results:
            output = result.get("output", {})
            print(
                f"  - Agent: {result.get('agent')}, Query Condition: {output.get('query_condition', 'N/A')}"
            )


@pytest.mark.asyncio
async def test_user_agent_find_specific():
    """U-03: 특정 사용자 조회"""
    session_id = generate_session_id("u03")
    query = f"Find user {TEST_TARGET_USER}. admin_email: {TEST_ADMIN_EMAIL}"

    print(f"\n🔍 Query: {query}")
    events = await stream_workflow(session_id, query)

    assert len(events) > 0, "No events received"


# =============================================================================
# 2. Drive Agent Tests
# =============================================================================
@pytest.mark.asyncio
async def test_drive_agent_list_public():
    """D-01: 공개 파일 조회"""
    session_id = generate_session_id("d01")
    query = f"Check for public files for user '{TEST_TARGET_USER}'. admin_email: {TEST_ADMIN_EMAIL}"

    print(f"\n🔍 Query: {query}")
    events = await stream_workflow(session_id, query)

    assert len(events) > 0, "No events received"

    # Verify drive_agent was called
    results = get_agent_results(events)
    drive_results = [r for r in results if r.get("agent") == "drive_agent"]

    if drive_results:
        for result in drive_results:
            output = result.get("output", {})
            print(
                f"  - Mode: {output.get('mode')}, Filter: {output.get('filter_type')}"
            )


@pytest.mark.asyncio
async def test_drive_agent_scan_domain():
    """D-02: 도메인 전체 공개 파일 스캔 (읽기 전용)"""
    session_id = generate_session_id("d02")
    query = f"Scan all public files shared with anyone for user {TEST_TARGET_USER}. admin_email: {TEST_ADMIN_EMAIL}"

    print(f"\n🔍 Query: {query}")
    events = await stream_workflow(session_id, query)

    assert len(events) > 0, "No events received"


# =============================================================================
# 3. Mail Agent Tests - Pipeline Tests
# =============================================================================

# Test target for mail pipeline (different from drive/user tests)
TEST_MAIL_USER = "dev.test@beta.netkillersoft.com"
MAIL_PERIOD_START = "2025-12-01"
MAIL_PERIOD_END = "2025-12-20"


@pytest.mark.asyncio
async def test_mail_agent_fetch_yesterday():
    """M-01: 어제 수신된 메일 조회"""
    session_id = generate_session_id("m01")
    query = f"{TEST_MAIL_USER}의 어제 수신된 메일을 조회해줘. admin_email: {TEST_ADMIN_EMAIL}"

    print(f"\n🔍 Query: {query}")
    events = await stream_workflow(session_id, query)

    assert len(events) > 0, "No events received"
    
    status = get_workflow_status(events)
    print(f"\n📊 Workflow Status: {status}")
    
    # Log results
    results = get_agent_results(events)
    for result in results:
        output = result.get("output", {})
        if "fetch_result" in output:
            fetch_result = output.get("fetch_result", {})
            print(f"  - Emails fetched: {len(fetch_result.get('emails', []))}")


@pytest.mark.asyncio
async def test_mail_agent_fetch_period():
    """M-02: 특정 기간 메일 조회 (2025/12/01 ~ 2025/12/20)"""
    session_id = generate_session_id("m02")
    query = f"{TEST_MAIL_USER}의 {MAIL_PERIOD_START}부터 {MAIL_PERIOD_END}까지 메일을 조회해줘. admin_email: {TEST_ADMIN_EMAIL}"

    print(f"\n🔍 Query: {query}")
    events = await stream_workflow(session_id, query)

    assert len(events) > 0, "No events received"
    
    status = get_workflow_status(events)
    print(f"\n📊 Workflow Status: {status}")


# =============================================================================
# 3.1 Mail Pipeline - Single Request (Full Pipeline)
# =============================================================================
@pytest.mark.asyncio
@pytest.mark.slow
async def test_mail_pipeline_full_yesterday():
    """MP-01: 전체 파이프라인 - 어제 메일 조회 → 분석 → 스팸 신고"""
    session_id = generate_session_id("mp01")
    
    # Single request that triggers full pipeline
    query = f"""
    {TEST_MAIL_USER}의 어제 수신된 메일을 조회하고, 
    스팸 여부를 분석한 후, 
    스팸으로 판단된 메일을 신고해줘.
    admin_email: {TEST_ADMIN_EMAIL}
    """.strip()

    print(f"\n🔍 Query: {query}")
    events = await stream_workflow(session_id, query, timeout=REQUEST_TIMEOUT_LONG)

    assert len(events) > 0, "No events received"
    
    status = get_workflow_status(events)
    print(f"\n📊 Pipeline Status: {status}")
    
    # Log all steps
    results = get_agent_results(events)
    print(f"📊 Total Steps: {len(results)}")
    for i, result in enumerate(results):
        agent = result.get("agent", "unknown")
        step_status = result.get("status", "unknown")
        print(f"  Step {i+1}: {agent} - {step_status}")


@pytest.mark.asyncio
@pytest.mark.slow
async def test_mail_pipeline_full_period():
    """MP-02: 전체 파이프라인 - 특정 기간 메일 조회 → 분석 → 스팸 신고"""
    session_id = generate_session_id("mp02")
    
    query = f"""
    {TEST_MAIL_USER}의 {MAIL_PERIOD_START}부터 {MAIL_PERIOD_END}까지 메일을 조회하고,
    스팸 분석 후 스팸 메일을 신고해줘.
    admin_email: {TEST_ADMIN_EMAIL}
    """.strip()

    print(f"\n🔍 Query: {query}")
    events = await stream_workflow(session_id, query, timeout=REQUEST_TIMEOUT_LONG)

    assert len(events) > 0, "No events received"
    
    status = get_workflow_status(events)
    print(f"\n📊 Pipeline Status: {status}")


# =============================================================================
# 3.2 Mail Pipeline - Step by Step (Multi-turn Conversation)
# =============================================================================
@pytest.mark.asyncio
@pytest.mark.slow
async def test_mail_pipeline_stepwise_yesterday():
    """MP-03: 단계별 파이프라인 - 어제 메일 (조회 → 분석 → 스팸 신고)"""
    session_id = generate_session_id("mp03_stepwise")
    
    # === STEP 1: 메일 조회 ===
    print("\n" + "=" * 60)
    print("📧 STEP 1: 메일 조회")
    print("=" * 60)
    
    query1 = f"{TEST_MAIL_USER}의 어제 수신된 메일을 조회해줘. admin_email: {TEST_ADMIN_EMAIL}"
    print(f"🔍 Query: {query1}")
    
    events1 = await stream_workflow(session_id, query1)
    assert len(events1) > 0, "Step 1: No events received"
    
    status1 = get_workflow_status(events1)
    print(f"📊 Step 1 Status: {status1}")
    
    # Check if emails were fetched
    results1 = get_agent_results(events1)
    email_count = 0
    for result in results1:
        output = result.get("output", {})
        if "fetch_result" in output:
            fetch_result = output.get("fetch_result", {})
            email_count = len(fetch_result.get("emails", []))
            print(f"📬 Emails fetched: {email_count}")
    
    if email_count == 0:
        print("⚠️ No emails found, skipping analysis and action steps")
        return
    
    # === STEP 2: 스팸 분석 ===
    print("\n" + "=" * 60)
    print("🔬 STEP 2: 스팸 분석")
    print("=" * 60)
    
    query2 = "조회된 메일을 스팸 분석해줘."
    print(f"🔍 Query: {query2}")
    
    events2 = await stream_workflow(session_id, query2)
    assert len(events2) > 0, "Step 2: No events received"
    
    status2 = get_workflow_status(events2)
    print(f"📊 Step 2 Status: {status2}")
    
    # Check analysis results
    results2 = get_agent_results(events2)
    spam_count = 0
    for result in results2:
        output = result.get("output", {})
        if "analysis_result" in output or "spam" in str(output).lower():
            analysis = output.get("analysis_result", output)
            if isinstance(analysis, dict):
                spam_count = analysis.get("spam_count", 0)
            print(f"🚨 Analysis complete. Spam detected: {spam_count}")
    
    if spam_count == 0:
        print("✅ No spam detected, skipping action step")
        return
    
    # === STEP 3: 스팸 신고 ===
    print("\n" + "=" * 60)
    print("🚀 STEP 3: 스팸 신고")
    print("=" * 60)
    
    query3 = "스팸으로 분석된 메일을 신고해줘."
    print(f"🔍 Query: {query3}")
    
    events3 = await stream_workflow(session_id, query3)
    assert len(events3) > 0, "Step 3: No events received"
    
    status3 = get_workflow_status(events3)
    print(f"📊 Step 3 Status: {status3}")
    
    print("\n" + "=" * 60)
    print("✅ PIPELINE COMPLETE")
    print("=" * 60)


@pytest.mark.asyncio
@pytest.mark.slow
async def test_mail_pipeline_stepwise_period():
    """MP-04: 단계별 파이프라인 - 특정 기간 (조회 → 분석 → 스팸 신고)"""
    session_id = generate_session_id("mp04_stepwise")
    
    # === STEP 1: 메일 조회 ===
    print("\n" + "=" * 60)
    print(f"📧 STEP 1: 메일 조회 ({MAIL_PERIOD_START} ~ {MAIL_PERIOD_END})")
    print("=" * 60)
    
    query1 = f"{TEST_MAIL_USER}의 {MAIL_PERIOD_START}부터 {MAIL_PERIOD_END}까지 메일을 조회해줘. admin_email: {TEST_ADMIN_EMAIL}"
    print(f"🔍 Query: {query1}")
    
    events1 = await stream_workflow(session_id, query1)
    assert len(events1) > 0, "Step 1: No events received"
    
    status1 = get_workflow_status(events1)
    print(f"📊 Step 1 Status: {status1}")
    
    # === STEP 2: 스팸 분석 ===
    print("\n" + "=" * 60)
    print("� STEP 2: 스팸 분석")
    print("=" * 60)
    
    query2 = "조회된 메일을 스팸 분석해줘. 진행해줘."
    print(f"�🔍 Query: {query2}")
    
    events2 = await stream_workflow(session_id, query2)
    assert len(events2) > 0, "Step 2: No events received"
    
    status2 = get_workflow_status(events2)
    print(f"📊 Step 2 Status: {status2}")
    
    # === STEP 3: 스팸 신고 ===
    print("\n" + "=" * 60)
    print("🚀 STEP 3: 스팸 신고")
    print("=" * 60)
    
    query3 = "스팸 메일을 신고해줘. 진행해."
    print(f"🔍 Query: {query3}")
    
    events3 = await stream_workflow(session_id, query3)
    assert len(events3) > 0, "Step 3: No events received"
    
    status3 = get_workflow_status(events3)
    print(f"📊 Step 3 Status: {status3}")
    
    print("\n" + "=" * 60)
    print("✅ PIPELINE COMPLETE")
    print("=" * 60)




# =============================================================================
# 4. Planner / Orchestrator Tests
# =============================================================================
@pytest.mark.asyncio
async def test_planner_chaining_user_to_drive():
    """P-01: User Agent → Drive Agent 체이닝"""
    session_id = generate_session_id("p01")
    query = f"Find user '{TEST_TARGET_USER}' and check his public files. admin_email: {TEST_ADMIN_EMAIL}"

    print(f"\n🔍 Query: {query}")
    events = await stream_workflow(session_id, query)

    assert len(events) > 0, "No events received"

    # Should see both user_agent and drive_agent
    results = get_agent_results(events)
    agents_called = [r.get("agent") for r in results]

    print(f"\n📋 Agents called: {agents_called}")

    # 체이닝이 정상 작동하면 두 에이전트 모두 호출됨
    if len(results) >= 2:
        assert "user_agent" in agents_called or "drive_agent" in agents_called


@pytest.mark.asyncio
async def test_planner_multi_agent():
    """P-02: 멀티 에이전트 오케스트레이션"""
    session_id = generate_session_id("p02")
    query = f"{TEST_TARGET_USER}의 정보를 조회하고, 공개 파일과 최근 메일을 확인해줘. admin_email: {TEST_ADMIN_EMAIL}"

    print(f"\n🔍 Query: {query}")
    events = await stream_workflow(session_id, query)

    assert len(events) > 0, "No events received"

    results = get_agent_results(events)
    agents_called = [r.get("agent") for r in results]

    print(f"\n📋 Agents called: {agents_called}")


# =============================================================================
# 5. Context Retention Tests
# =============================================================================
@pytest.mark.asyncio
async def test_context_persistence():
    """C-01: 컨텍스트 유지 - 세션 간 admin_email 기억"""
    session_id = generate_session_id("c01")

    # Turn 1: admin_email 설정
    query1 = f"I am {TEST_ADMIN_EMAIL}"
    print(f"\n🔍 Turn 1: {query1}")
    events1 = await stream_workflow(session_id, query1)
    print(f"  Events: {len(events1)}")

    # Turn 2: admin_email 없이 요청
    query2 = f"Find user '{TEST_TARGET_USER}'."
    print(f"\n🔍 Turn 2: {query2}")
    events2 = await stream_workflow(session_id, query2)

    assert len(events2) > 0, "No events received in Turn 2"

    # Check if user_agent was successfully called
    results = get_agent_results(events2)
    if results:
        print(f"  ✅ Context retained - user_agent called without explicit admin_email")


@pytest.mark.asyncio
async def test_cross_agent_data_passing():
    """C-02: 에이전트 간 데이터 전달"""
    session_id = generate_session_id("c02")

    # Turn 1: 사용자 목록 조회
    query1 = f"Find users in Support department. admin_email: {TEST_ADMIN_EMAIL}"
    print(f"\n🔍 Turn 1: {query1}")
    events1 = await stream_workflow(session_id, query1)

    # Turn 2: 해당 사용자들의 파일 확인
    query2 = "Check their public files."
    print(f"\n🔍 Turn 2: {query2}")
    events2 = await stream_workflow(session_id, query2)

    assert len(events2) > 0, "No events received in Turn 2"

    results = get_agent_results(events2)
    agents_called = [r.get("agent") for r in results]

    print(f"\n📋 Agents called in Turn 2: {agents_called}")


# =============================================================================
# 6. Error Handling Tests
# =============================================================================
@pytest.mark.asyncio
async def test_invalid_request():
    """E-01: 잘못된 요청 처리"""
    session_id = generate_session_id("e01")
    query = "지원하지 않는 작업을 해줘: 파일을 삭제해줘"

    print(f"\n🔍 Query: {query}")
    events = await stream_workflow(session_id, query)

    # Should receive some response (error or need_info)
    print(f"  Events received: {len(events)}")
    for event in events:
        print(
            f"  - Type: {event.get('type')}, Message: {event.get('message', '')[:100]}"
        )


@pytest.mark.asyncio
async def test_missing_parameters():
    """E-02: 필수 파라미터 누락"""
    session_id = generate_session_id("e02")
    query = "Find user."  # No specific user or admin_email

    print(f"\n🔍 Query: {query}")
    events = await stream_workflow(session_id, query)

    # Should receive need_info or error
    print(f"  Events received: {len(events)}")


# =============================================================================
# 7. Korean Language Tests
# =============================================================================
@pytest.mark.asyncio
async def test_korean_user_query():
    """K-01: 한국어 사용자 조회 쿼리"""
    session_id = generate_session_id("k01")
    query = f"모든 사용자를 조회해줘. admin_email: {TEST_ADMIN_EMAIL}"

    print(f"\n🔍 Query: {query}")
    events = await stream_workflow(session_id, query)

    assert len(events) > 0, "No events received"


@pytest.mark.asyncio
async def test_korean_drive_query():
    """K-02: 한국어 드라이브 조회 쿼리"""
    session_id = generate_session_id("k02")
    query = f"{TEST_TARGET_USER}의 공개 공유 파일을 확인해줘. admin_email: {TEST_ADMIN_EMAIL}"

    print(f"\n🔍 Query: {query}")
    events = await stream_workflow(session_id, query)

    assert len(events) > 0, "No events received"


@pytest.mark.asyncio
async def test_korean_mail_query():
    """K-03: 한국어 메일 조회 쿼리"""
    session_id = generate_session_id("k03")
    query = f"{TEST_TARGET_USER}의 어제 안 읽은 메일을 확인해줘. admin_email: {TEST_ADMIN_EMAIL}"

    print(f"\n🔍 Query: {query}")
    events = await stream_workflow(session_id, query)

    assert len(events) > 0, "No events received"


# =============================================================================
# Main
# =============================================================================
if __name__ == "__main__":
    # Run a quick test
    async def main():
        print("=" * 60)
        print("Real E2E Test Runner")
        print("=" * 60)

        print("\n🔍 Testing User Agent - Find All Users")
        await test_user_agent_find_all()

        print("\n✅ Test completed!")

    asyncio.run(main())
