import json
import logging
from google.adk.agents import Agent
from google.adk.runners import Runner
from google.adk.sessions.in_memory_session_service import InMemorySessionService
from google.genai import types
import traceback
from app.query_rag import retrieve_planning_context

logger = logging.getLogger("planner")

PLANNER_PROMPT = """
You are a Google Workspace Workflow Planner.
Analyze user requests and create execution plans as JSON.

[CORE RESPONSIBILITIES]
1. Determine which agent(s) to use based on user intent.
2. Check KNOWLEDGE BASE CONTEXT for routing decisions and input formats.
3. Return a valid JSON execution plan.

[AGENTS AVAILABLE]
- `user_agent`: Search/find users (e.g., suspended, archived users)
- `drive_agent`: Drive operations with modes: read, search, move, cleanup
- `mail_agent`: Email operations with modes: fetch, analyze

[CRITICAL RULES - Always Follow]
1. **Unsupported Features**: If KNOWLEDGE BASE says feature is UNSUPPORTED:
   → Return `{"execution_mode": "ask_user", "message": "설명...", "steps": []}`
   
2. **Email-Only Input**: If user provides ONLY an email (e.g., "john@example.com"):
   → Use as `target_user` for the previous/pending operation
   → Continue with last action using this email
   
3. **Implicit Context**: If user requests an action without specifying target:
   → ASSUME target is "users from previous step"
   → SKIP `user_agent`, start with action agent directly

4. **Specific Email Mentioned**: If user mentions "user@domain.com의 드라이브":
   → SKIP `user_agent`
   → Use action agent with `target_user` set to that email

5. **Vague Mail Request**: If user says "메일 조회", "메일 확인", "메일 보고 싶어":
   → Route to `mail_agent` with mode: `fetch`
   → If `admin_email` is in session, suggest using it as `user_email`
   → Ask for date option: "기간을 선택해주세요: 1) 어제 메일, 2) 특정 기간"

6. **Only Analyze Request**: If user requests ONLY "스팸 분석", "분석 진행", "analyze":
   → Create 1-step plan: mail_agent with mode: "analyze" and action: "analyze"
   → mail_agent checks if fetch data exists, returns error if not

7. **Combined Fetch+Analyze Request**: If user says "조회 후 분석", "메일 조회하고 분석", "fetch and analyze":
   → Create 1-step plan: mail_agent with mode: "fetch"
   → After fetch completes, Engine will ask for confirmation before analyze
   → This approach ensures proper session handling

8. **Report Spam Request**: If user says "신고", "report", "신고 진행", "스팸 신고":
   → Create 1-step plan: mail_agent with mode: "report" and action: "report"
   → mail_agent checks if analysis data exists, returns error if not

[OUTPUT FORMAT]

Always return valid JSON:
{
  "execution_mode": "single" | "multi",
  "steps": [
    {"agent": "agent_name", "input": {...}, "description": "..."}
  ]
}

IMPORTANT: Refer to KNOWLEDGE BASE CONTEXT (below) for:
- Detailed agent input formats and parameters
- Routing examples for different request types
- Supported vs unsupported features
"""
from typing import Optional


# ⚠️ 변경 1: async 키워드 추가, cached_agents 파라미터 추가
async def run_planner(
    model_name: str,
    user_request: str,
    cached_agents: Optional[list[str]] = None,
    session_context: Optional[dict] = None,
) -> dict:
    session_service = InMemorySessionService()

    await session_service.create_session(
        app_name="planner_app", user_id="planner_user", session_id="planner_session"
    )

    # 동적 프롬프트 생성: 캐시된 에이전트 정보 주입
    final_prompt = PLANNER_PROMPT

    # RAG 컨텍스트 조회 및 주입
    rag_context = retrieve_planning_context(user_request)
    if rag_context:
        rag_section = f"""

        [KNOWLEDGE BASE CONTEXT - USE THIS FOR ROUTING DECISIONS]
        The following information was retrieved from the system knowledge base:
        ---
        {rag_context}
        ---
        Use this context to determine:
        1. Whether the requested feature is supported or unsupported.
        2. Which agent to route to and with what parameters.
        3. What alternatives to suggest if unsupported.
        """
        final_prompt = final_prompt + rag_section
        logger.info(f"📚 RAG context injected into planner prompt")

    if cached_agents:
        cache_context = f"""

        [SESSION CACHE STATUS]
        The following agents have cached results from previous operations in this session:
        - Cached: {', '.join(cached_agents)}

        [CACHE UTILIZATION RULE - CRITICAL]
        When planning, check if prerequisite data is already cached:
        1. If "user" is cached AND user requests drive/mail action → SKIP user_agent, start with action agent directly.
        2. If "drive" is cached AND user requests permission cleanup → SKIP file scan, start with cleanup directly.
        3. If "mail" is cached AND user requests spam analysis → SKIP mail fetch, start with analysis directly.

        DO NOT re-query data that is already cached unless user explicitly asks for NEW data.
        Examples of re-query triggers: "다시 조회", "새로 검색", "다른 조건으로"
        """
        final_prompt = final_prompt + cache_context
        logger.info(f"📦 Planner received cached agents: {cached_agents}")

    # ⭐ Session context 주입 (에이전트별 필수 인자가 다름)
    if session_context:
        has_admin = bool(session_context.get("admin_email"))
        has_domain = bool(session_context.get("domain"))
        has_user_email = bool(session_context.get("user_email"))
        has_date_option = bool(
            session_context.get("date_option") or session_context.get("start_date")
        )

        context_section = f"""

        [SESSION CONTEXT STATUS]
        - admin_email: {"✅ " + session_context.get("admin_email", "") if has_admin else "❌ NOT SET"}
        - domain: {"✅ " + session_context.get("domain", "") if has_domain else "❌ NOT SET"}
        - user_email: {"✅ " + session_context.get("user_email", "") if has_user_email else "❌ NOT SET"}
        - date_option: {"✅ " + str(session_context.get("date_option", "")) if has_date_option else "❌ NOT SET"}
        
        [AGENT-SPECIFIC CREDENTIAL RULES - CRITICAL]
        Different agents have different required parameters:
        
        1. **user_agent, drive_agent**: Require `admin_email` AND `domain`
           - If missing, return: {{"execution_mode": "ask_user", "message": "admin_email과 domain을 알려주세요.", "steps": []}}
        
        2. **mail_agent**: Requires `user_email` AND `date_option`
           - Does NOT need admin_email or domain
           - If missing, return: {{"execution_mode": "ask_user", "message": "어떤 사용자의 메일을 조회할까요? 그리고 기간을 알려주세요. (예: john@example.com, 어제)", "steps": []}}
        
        Match the required parameters to the agent being used!
        """
        final_prompt = final_prompt + context_section
        logger.info(
            f"🔐 Planner received session context: admin={has_admin}, domain={has_domain}, user_email={has_user_email}"
        )

    planner = Agent(
        name="planner_agent",
        model=model_name,
        instruction=final_prompt,
    )

    runner = Runner(
        agent=planner, app_name="planner_app", session_service=session_service
    )

    logger.info(f"🧠 Planning for: {user_request}")

    input_message = types.Content(role="user", parts=[types.Part(text=user_request)])

    final_text = ""  # 초기화

    try:
        async for event in runner.run_async(
            user_id="planner_user",
            session_id="planner_session",
            new_message=input_message,
        ):
            # 🔍 디버깅용 로그 (확인 후 주석 처리 가능)
            # print(f"📦 [EVENT] Author: {getattr(event, 'author', 'Unknown')}")

            # ⚠️ 핵심 수정: author가 'model' 또는 'planner_agent'인 경우를 모두 허용
            # event.author가 'user'가 아닌 모든 메시지를 수집하는 것이 가장 안전합니다.
            if event.author != "user" and event.content:
                if hasattr(event.content, "parts") and event.content.parts:
                    for part in event.content.parts:
                        if hasattr(part, "text") and part.text:
                            final_text += part.text
                elif hasattr(event.content, "text") and event.content.text:
                    final_text += event.content.text

        # -------------------------------------------------------------
        # 결과 처리 로직
        # -------------------------------------------------------------
        if not final_text.strip():
            logger.error("❌ Planner Error: Model returned EMPTY response.")
            return {"execution_mode": "single", "steps": []}

        # Markdown Code block 제거 (로그에 ```json이 포함되어 있었으므로 필수)
        clean_text = final_text
        if "```" in clean_text:
            clean_text = clean_text.replace("```json", "").replace("```", "").strip()

        logger.info(f"📝 Raw Plan: {clean_text[:50]}...")  # 로그 확인용

        plan = json.loads(clean_text)
        logger.info(f"📋 Plan created: {len(plan.get('steps', []))} steps")
        return plan

    except json.JSONDecodeError as e:
        logger.error(f"❌ JSON Parsing Failed.\nRaw Text: {final_text}")
        logger.warning(f"⚠️ Planner sent plain text (Question): {final_text}")

        # 에러 대신 'ask_user'라는 특수 모드로 응답 반환
        return {
            "execution_mode": "ask_user",
            "message": final_text,  # "어떤 작업을 원하시나요?" 같은 문장
            "steps": [],
        }

    except Exception as e:
        # ⚠️ 여기가 핵심: 진짜 에러 원인을 출력
        logger.error(f"❌ Critical Planner Error: {str(e)}")
        traceback.print_exc()  # 터미널에 상세 에러 출력
        raise e
