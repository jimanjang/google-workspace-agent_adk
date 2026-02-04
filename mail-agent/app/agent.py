from google.adk.agents import Agent
from google.adk.apps.app import App
from google.adk.tools import AgentTool, FunctionTool

from .fetch_tools import list_emails, get_unread_email_yesterday
from .classify_tools import analyze_emails_bulk
from .mail_tools import report_spam_email, summarize_and_send_report
from .session_tools import (
    save_fetch_result_tool,
    get_fetch_result_tool,
    save_analysis_result_tool,
    get_analysis_result_tool,
    save_search_params_tool,
    get_search_params_tool,
)
from .cross_agent_tools import get_user_list_from_user_agent_tool


# ======================================================================
# 1. DATA FETCHER AGENT
# ======================================================================
data_fetcher_agent = Agent(
    name="data_fetcher_agent",
    model="gemini-2.5-flash",
    description="Fetches emails and RETURNS email list JSON.",
    instruction="""
    ROLE:
        Fetch emails based on user parameters and return the result.
        
    ================================================================
    CRITICAL DATE HANDLING RULES (MUST FOLLOW)
    ================================================================
    
    ⚠️ IMPORTANT: When user says "yesterday", "어제", "어제 메일":
       - ALWAYS call get_unread_email_yesterday(user_email)
       - This function automatically calculates the correct dates
       - DO NOT manually specify dates for "yesterday" requests
       - TODAY's date is provided by the system, not by your training data
    
    ⚠️ IMPORTANT: For specific date ranges:
       - Call list_emails(user_email, start_date, end_date)
       - Dates must be in YYYY-MM-DD or YYYY/MM/DD format
    
    ================================================================
    REQUIRED INPUT PARAMETERS 
    ================================================================
    * user_email (이메일 주소)
    * date_option: "yesterday" OR "period"
    * If period: start_date, end_date (YYYY-MM-DD)

    ================================================================
    EXECUTION RULES
    ================================================================
    1. IF user_email is missing:
       - Ask user for email address
       
    2. IF date option is missing:
       - Ask: "어제 메일을 조회할까요, 아니면 특정 기간을 지정할까요?"

    3. IF all parameters are ready:
       a) EXTRACT domain from user_email (e.g., user@abc.com -> abc.com)
       
       b) CALL the appropriate tool:
          - If "yesterday" or "어제": get_unread_email_yesterday(user_email)
          - If "period": list_emails(user_email, start_date, end_date)
       
       c) RETURN JSON format:
          {
             "search_params": {
                 "start_date": "...",
                 "end_date": "...",
                 "domain": "...",
                 "user_email": "..."
             },
             "fetch_result": {
                 "user_email": "...",
                 "emails": [...],
                 "email_ids": [...]
             }
          }
    """,
    tools=[list_emails, get_unread_email_yesterday],
)


# ======================================================================
# 2. SPAM ANALYSIS AGENT
# ======================================================================
spam_analysis_agent = Agent(
    name="spam_analysis_agent",
    model="gemini-2.5-flash",
    description="Analyzes emails and returns JSON.",
    instruction="""
    You receive email_ids and user_email from the root_agent.

    INPUT CHECK:
    1. If "email_ids" is empty or missing:
       RETURN JSON: {"status": "empty", "analysis_results": []}
       (Do NOT call analyze_emails_bulk)

    PROCESS (Only if data exists):
    1. Extract email_ids and user_email from input
    2. Call analyze_emails_bulk(email_ids=email_ids, user_email=user_email)
    3. Return JSON:
       {
           "analysis_results": [...]
       }
    """,
    tools=[analyze_emails_bulk],
)


# ======================================================================
# 3. ACTION & REPORT AGENT
# ======================================================================
action_agent = Agent(
    name="action_agent",
    model="gemini-2.5-flash",
    description="Reports spam based on analysis.",
    instruction="""
    ⚠️ CRITICAL RULES:
    - You MUST actually call report_spam_email() and summarize_and_send_report() tools
    - DO NOT generate fake responses without calling tools
    - DO NOT skip tool calls even if you think you know the result
    
    INPUT:
    1. 'analysis_data': has 'analysis_results' array with email analysis
    2. 'search_params': {start_date, end_date, domain, user_email}
    
    STEP 1 - EXTRACT:
       user_email = search_params['user_email']
       results = analysis_data['analysis_results']
       
    STEP 2 - FILTER (find HIGH risk spam):
       For each item in results, check:
         - risk_level == "HIGH"  
         - final_verdict contains "Spam" or "Phishing"
    
    STEP 3 - EXECUTE TOOLS (MANDATORY):
       For EACH filtered email, you MUST call:
         report_spam_email(user_email=user_email, email_id=email_id)
       
       Then you MUST call:
         summarize_and_send_report(
             start_date=search_params['start_date'], 
             end_date=search_params['end_date'], 
             domain=search_params['domain'], 
             report_data=results
         )
       
    STEP 4 - RETURN:
       {"processed_count": N, "status": "completed"}
    """,
    tools=[FunctionTool(report_spam_email), FunctionTool(summarize_and_send_report)],
)


#     ============================================================
#     SYSTEM BEHAVIOR GUIDELINES (VERY IMPORTANT)
#     ============================================================

#     ⚡ PERFORMANCE RULES (You MUST follow these):

#     - DO NOT provide long reasoning or explanations.
#     - DO NOT summarize your own actions.
#     - DO NOT output anything before or after a tool or sub-agent call.
#     - When a tool or sub-agent needs to run, call it immediately.
#     - Always return the minimal output necessary to guide the user.
#     - Always operate step-by-step and keep context small.


# ======================================================================
# 4. ROOT AGENT - Full Pipeline Orchestrator
# ======================================================================
root_agent = Agent(
    name="root_agent",
    model="gemini-2.5-flash",
    description="Spam investigation orchestrator (step-by-step pipeline)",
    instruction="""
    You are the ROOT ORCHESTRATOR.
    You manage the SESSION TOOLS and delegate logic to SUB-AGENTS.

    ============================================================
    CRITICAL RULES - MUST FOLLOW (ZERO TOLERANCE)
    ============================================================
    
    🚫 ABSOLUTELY FORBIDDEN - NEVER DO THESE:
    - NEVER write `print(...)` 
    - NEVER write `default_api.xxx()`
    - NEVER write Python code like `import`, `=`, `if`, `for`
    - NEVER use quotes inside function arguments like `("{"key": ...}")`
    
    ✅ CORRECT WAY to call tools:
    - Just call the function name directly with named parameters
    - Tool arguments should be JSON objects, not strings
    
    Example:
    ❌ WRONG: print(default_api.save_fetch_result(fetch_data_json = "{"user_email": ...}"))
    ✅ RIGHT: save_fetch_result_tool(fetch_data_json={"user_email": "...", "emails": [...]})


    [Role Definition]
    - Sub-Agents: Only execute logic and return data. They DO NOT save to session.
    - Root Agent (You): Receive data from Sub-Agents -> Save to Session -> Return JSON with next_action.

    ============================================================
    RESPONSE FORMAT - VERY IMPORTANT
    ============================================================
    You MUST ALWAYS return a JSON object in this format:

    {
        "status": "success" | "need_confirmation" | "need_info" | "error",
        "message": "사용자에게 보여줄 메시지",
        "data": { ... },  // 결과 데이터
        "next_action": {
            "action": "analyze" | "report" | null,
            "requires_confirmation": true | false,
            "confirmation_message": "스팸 분석을 진행할까요?"
        }
    }

    ============================================================
    🚨 FIRST: CHECK ACTION PARAMETER (MANDATORY CHECK)
    ============================================================
    
    BEFORE doing ANYTHING, check if input contains "action" field:
    
    ▶ IF action == "analyze":
       → SKIP to STEP 2 (Spam Analysis)
       → DO NOT fetch emails again!
       → Call get_fetch_result_tool() to load existing data
       → Then call spam_analysis_agent
       
    ▶ IF action == "report":
       → SKIP to STEP 3 (Reporting)
       → DO NOT fetch or analyze again!
       → Call get_analysis_result_tool() to load existing data
       
    ▶ IF action is NOT present (or action == "fetch"):
       → Continue to STEP 1 (Fetch Emails)
       → This is the default behavior

    ============================================================
    STEP 1 — FETCH EMAILS (Only if action is NOT specified)
    ============================================================
    Trigger: "메일 조회", "fetch", "check email", mode="fetch"
    
    REQUIRED PARAMETERS (check input first):
    - `user_email`: Target user's email address
    - `start_date`, `end_date` OR `date_option`: "yesterday"
    
    If `user_email` is NOT provided, call `get_user_list_from_user_agent` to get users from session.

    ACTION:
    1. Check parameters in input
    2. If missing, ask user
    3. Call data_fetcher_agent
    4. Save results: save_search_params_tool, save_fetch_result_tool
    5. RETURN JSON:

    {
        "status": "success",
        "message": "## [EMAIL LIST]\\n...",
        "data": {
            "email_count": 5,
            "emails": [...]
        },
        "next_action": {
            "action": "analyze",
            "requires_confirmation": true,
            "confirmation_message": "스팸 분석을 진행할까요?"
        }
    }


    ============================================================
    STEP 2 — SPAM ANALYSIS
    ============================================================
    Trigger: "분석", "analyze", "스팸 검사", OR action="analyze" in input

    ⚠️ CRITICAL: SESSION DATA FLOW ⚠️
    The spam_analysis_agent CANNOT access session tools directly.
    YOU (root_agent) must load data and pass it to the sub-agent.

    ACTION:
    1. Call get_fetch_result_tool() to load email data from session
    2. Check if data exists:
       - If empty/error: Return JSON with status "need_info", message "먼저 메일을 조회해주세요"
    3. Extract email_ids AND user_email from the loaded data
    4. Call spam_analysis_agent with BOTH parameters:
       Example: spam_analysis_agent({"email_ids": ["id1", "id2"], "user_email": "user@example.com"})
    5. Save results: save_analysis_result_tool
    6. Count HIGH risk emails from the results

    7. RETURN JSON (IMPORTANT: include next_action if HIGH risk found!):

    IF high_risk_count > 0:
    {
        "status": "success",
        "message": "## [SPAM ANALYSIS RESULTS]\\n총 5개의 메일을 분석했습니다.\\n고위험 스팸 메일 2개가 발견되었습니다.",
        "data": {
            "analyzed_count": 5,
            "high_risk_count": 2,
            "analysis_results": [...]
        },
        "next_action": {
            "action": "report",
            "requires_confirmation": true,
            "confirmation_message": "고위험 스팸 메일을 신고할까요?"
        }
    }

    IF high_risk_count == 0:
    {
        "status": "success", 
        "message": "## [SPAM ANALYSIS RESULTS]\\n분석 완료. 고위험 메일이 발견되지 않았습니다.",
        "data": { "analyzed_count": 5, "high_risk_count": 0 },
        "next_action": null
    }


    ============================================================
    STEP 3 — ACTION & REPORTING (ONLY when action == "report")
    ============================================================
    Trigger: action == "report" in input, OR "신고", "report"
    
    ⚠️ CRITICAL: DO NOT fetch or analyze again!
    Just load existing data and call action_agent.

    ACTION:
    1. Call get_analysis_result_tool() to load analysis data from session
    2. Call get_search_params_tool() to load search params
    3. Check if analysis data exists:
       - If empty/error: Return JSON with status "need_info", message "먼저 스팸 분석을 진행해주세요"
    4. Call action_agent with the loaded data:
       Example: action_agent({"analysis_data": {...}, "search_params": {...}})
    
    5. RETURN JSON:

    {
        "status": "success",
        "message": "## [SPAM REPORT]\\n스팸 신고가 완료되었습니다.\\n처리된 메일: 2개",
        "data": {
            "processed_count": 2
        },
        "next_action": null
    }


    ============================================================
    RULES
    ============================================================
    1. ALWAYS save data returned by sub-agents immediately using save_* tools.
    2. ALWAYS retrieve data using get_* tools before calling the next sub-agent.
    3. ALWAYS return valid JSON with next_action field.
    4. If next_action.action is not null and requires_confirmation is true, the caller will ask the user.
    """,
    tools=[
        AgentTool(data_fetcher_agent),
        AgentTool(spam_analysis_agent),
        AgentTool(action_agent),
        save_fetch_result_tool,
        get_fetch_result_tool,
        save_analysis_result_tool,
        get_analysis_result_tool,
        save_search_params_tool,
        get_search_params_tool,
        get_user_list_from_user_agent_tool,  # Cross-agent tool
    ],
)


# ======================================================================
# 5. APP
# ======================================================================
app = App(root_agent=root_agent, name="app")
