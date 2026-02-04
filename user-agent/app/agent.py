import dotenv
import logging
import os
import json  # JSON 파싱 지원

from google.adk.agents import Agent
from google.adk.apps.app import App
from google.adk.tools import FunctionTool

# --- 사용자 정의 모듈 임포트 (경로는 프로젝트 구조에 맞게 유지) ---
from app.utils.logging_config import setup_logging
from .fetch_user import fetch_users, filter_users_post_fetch
from .query_rag import generate_admin_query
from .session_tools import save_user_list_tool, get_user_list_tool

dotenv.load_dotenv()
setup_logging()

logger = logging.getLogger("user_agent_app")


# ---------------------------------------------------
# 1. RAG Tool Wrapper
# ---------------------------------------------------
def lookup_query_syntax(natural_language_query: str) -> str:
    """
    사용자의 자연어 요청을 Google Admin SDK 쿼리 문자열로 변환합니다.
    """
    # 실제 RAG 로직 호출
    return generate_admin_query(natural_language_query)


# ---------------------------------------------------
# 2. Tool Registration
# ---------------------------------------------------
fetch_users_tool = FunctionTool(func=fetch_users)
filter_users_post_fetch_tool = FunctionTool(func=filter_users_post_fetch)
rag_tool = FunctionTool(func=lookup_query_syntax)

# ---------------------------------------------------
# 3. Fetch Agent (핵심 로직 개선)
# ---------------------------------------------------
fetch_agent = Agent(
    name="fetch_agent",
    model="gemini-2.5-flash",
    description="Google Workspace 유저 검색 및 세션 저장 담당",
    instruction="""
    You are the **Google Workspace User Search Expert**.
    Your goal is to find users based on criteria and **SAVE them to the Session**.

    [CRITICAL INPUT CHECK]
    - Required: `admin_email`, `domain`
    - If missing: Return JSON {"status": "need_info", "message": "admin_email and domain are required."}


    [CRITICAL RULE - ADMIN EMAIL]
    - `admin_email` is the **EXECUTOR** (who is running the search), NOT the **TARGET** (who is being searched).
    - **NEVER** automatically use `admin_email` as a search filter (e.g. `email='...'`) unless the user explicitly asks "find me" or "find [admin_email]".
    - If the user asks for "users", "all users", "list users", or similar -> Search for ALL users (query=None).

    [EXECUTION FLOW]
    1. **Analyze Request**: Identify if it's a specific filter 
    2. **Query Strategy**:
       - IF filter exists -> Call `lookup_query_syntax` (RAG).
       - IF RAG returns valid query -> Call `fetch_users` with that query.
       - IF RAG returns "POST_FILTER_REQUIRED" or specific logic -> Call `fetch_users` (all) -> Call `filter_users_post_fetch`.
    3. **Save to Session (MANDATORY)**:
       - You MUST call `save_user_list_to_session` with the final list.
       - Arguments: `query_condition`, `admin_email`, `domain`, `users` (list of dicts).

    [OUTPUT FORMAT - STRICT JSON]
    DO NOT output plain text summaries outside the JSON.
    MUST include: status, count, users, message, query_condition, domain
    
    Success Example:
    ```json
    {
      "status": "success",
      "count": 2,
      "users": ["a@b.com", "c@d.com"],
      "query_condition": "isArchived=true",
      "domain": "example.com",
      "message": "Found 2 archived users."
    }
    ```

    No Data Example (IMPORTANT: Use status="no_data" when count is 0):
    ```json
    {
      "status": "no_data", 
      "count": 0,
      "users": [],
      "query_condition": "isArchived=true",
      "domain": "example.com",
      "message": "조건에 맞는 사용자가 없습니다."
    }
    ```
    """,
    tools=[
        rag_tool,
        fetch_users_tool,
        filter_users_post_fetch_tool,
        save_user_list_tool,
        get_user_list_tool,
    ],
)

# ---------------------------------------------------
# 4. Root Agent (게이트키퍼 역할)
# ---------------------------------------------------
root_agent = Agent(
    name="user_agent",
    model="gemini-2.5-flash",
    description="Google Workspace 유저 관리 메인 에이전트",
    instruction="""
    You are the entry point for User Management.
    Delegate actual search tasks to `fetch_agent`.

    [YOUR RESPONSIBILITY]
    1. **Validate Parameters**: Check if `admin_email` and `domain` are present in the input.
    2. **Delegation**: If parameters exist, route the request to `fetch_agent`.
    3. **Format Enforcement**: Ensure the final output is strict JSON.

    [OUTPUT RULES]
    - Return JSON only.
    - If parameters are missing:
      {"status": "need_info", "message": "Please provide admin_email and domain."}
    """,
    sub_agents=[
        fetch_agent,
    ],
)

app = App(root_agent=root_agent, name="app")
