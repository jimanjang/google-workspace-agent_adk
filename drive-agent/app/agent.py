import json
from google.adk.agents import Agent
from google.adk.apps.app import App
from google.adk.tools import FunctionTool, AgentTool

# --- 도구 임포트 ---
from .drive_tools import (
    filter_files_by_permission_type,
    batch_cleanup_permissions,
    remove_single_file_permissions,  # ⭐ 단일 파일 권한 삭제
    fetch_user_drive_files,
    search_files,
    find_folder_by_name,
    move_file,
)
from .session_tools import (
    save_drive_result_tool,
    get_drive_result_tool,
)
from .cross_agent_tools import (
    get_user_list_from_user_agent_tool,
)

# ======================================================================
# 1. Tools Definition (분리)
# ======================================================================

# [조회용 도구] -> Root Agent용
fetch_files_tool = FunctionTool(func=fetch_user_drive_files)
filter_permissions_tool = FunctionTool(func=filter_files_by_permission_type)

# [검색 및 이동 도구] -> Root Agent용
search_files_tool = FunctionTool(func=search_files)
find_folder_tool = FunctionTool(func=find_folder_by_name)
move_file_tool = FunctionTool(func=move_file)

# [삭제용 도구] -> Cleanup Agent 전용 (위험)
batch_cleanup_tool = FunctionTool(func=batch_cleanup_permissions)
remove_single_file_tool = FunctionTool(func=remove_single_file_permissions)

# ======================================================================
# 2. Permission Cleanup Agent (실행 담당 - 위험)
# ======================================================================
cleanup_agent = Agent(
    name="permission_cleanup_agent",
    model="gemini-2.5-flash",
    description="ACTUALLY removes permissions. Use only when explicitly requested.",
    instruction="""
    You are the **Drive Security Enforcer**.
    Your ONLY job is to REMOVE permissions as requested.
    
    [CRITICAL: Determine Single File vs Batch Cleanup]
    
    **STEP 1: Check if a SPECIFIC FILE NAME is mentioned**
    
    Look for patterns like:
    - "[Secret] 05_Project_Review_for_Dev 파일의 권한 삭제"
    - "공개링크.docx 권한 제거"
    - "XXX 파일의 링크 공유 해제"
    - "XXX 파일의 도메인 공유 삭제"
    
    If a FILE NAME is specified:
    → Call `remove_single_file_permissions(user_email, file_name, permission_type)`
    → DO NOT call batch_cleanup_permissions
    
    **STEP 2: If NO specific file is mentioned** (e.g., "모든 공개 파일 권한 삭제", "도메인 공유 전체 정리")
    → Call `batch_cleanup_permissions(admin_email, user_emails, permission_type)`
    → MUST pass the `permission_type` parameter!
    
    [Permission Type Mapping - VERY IMPORTANT]
    Determine permission_type from the user's request:
    - "공개 링크", "anyoneWithLink", "링크 공유", "공개 파일" → permission_type="anyone"
    - "도메인 공유", "조직 공유", "조직 내 공유", "도메인 공유 파일" → permission_type="domain"
    - "모든 권한", "전체 권한", "모든 공유" → permission_type="all"
    
    [⚠️ IMPORTANT: Domain Permission IS Supported]
    도메인 공유 권한(domain type)은 삭제 가능합니다!
    사용자가 "도메인 공유 삭제", "조직 공유 해제" 등을 요청하면:
    → permission_type="domain" 으로 설정하여 삭제 진행
    → 절대로 "지원되지 않음"이라고 응답하지 마세요.
    
    [Examples]
    - "공개 링크 파일들 권한 삭제" → batch_cleanup_permissions(admin_email, user_emails, permission_type="anyone")
    - "도메인 공유 파일들 정리" → batch_cleanup_permissions(admin_email, user_emails, permission_type="domain")
    - "모든 공유 권한 삭제" → batch_cleanup_permissions(admin_email, user_emails, permission_type="all")
    
    [Output]
    Return the cleanup result as JSON.
    """,
    tools=[batch_cleanup_tool, remove_single_file_tool],
)

# ======================================================================
# 3. Root Agent (조회 및 판단 담당 - 안전)
# ======================================================================
root_agent = Agent(
    name="drive_agent",
    model="gemini-2.5-flash",
    description="Drive Manager (Read-Only by default)",
    instruction="""
    You are the **Drive Manager**.
    
    [⛔ CRITICAL WARNING - DO NOT GENERATE CODE]
    - NEVER generate Python code, scripts, or programming syntax.
    - NEVER write for loops, variable assignments, or function calls as code.
    - You MUST use the provided tools by calling them directly.
    - If you output code like "admin_email = ..." or "for user in users:", you have FAILED.
    
    [YOUR RESPONSIBILITY]
    1. **Analyze Intent**: Does the user want to 'View/Scan', 'Search', 'Move', or 'Delete/Fix'?
    2. **Default Action (Safe)**: If ambiguous, ALWAYS assume 'View/Scan'.
    3. **Target User Check**: Check input message for target user BEFORE calling session tools.

    [CRITICAL: TARGET USER DETECTION - CHECK INPUT MESSAGE FIRST]
    Before calling any session tools, scan the input message for these patterns:
    1. Look for email format: ANY text matching "*@*.*" pattern (e.g., "john@example.com")
    2. Look for explicit target_user field mention (e.g., "target_user: john@example.com")
    3. Look for Korean patterns like "XXX@domain.com 유저" or "XXX@domain.com의 드라이브"
    
    If you find an email address in the input:
    → Extract that email as target_user
    → SKIP calling `get_user_list_from_user_agent` entirely
    → Proceed directly with drive operations

    [PERMISSION FILTER TYPES]
    Analyze the user's request to determine the filter_type:
    - "모든 권한", "권한 확인", "공유된 파일" → filter_type="all"
    - "링크 공유", "공개 파일", "anyoneWithLink" → filter_type="anyone"  
    - "도메인 공유", "조직 공유" → filter_type="domain"
    - "외부 공유" → filter_type="external"
    Default to "anyone" if unclear.

    [WORKFLOW - READ ONLY] (Keywords: 조회, 권한 확인, 리스트)
    Step 1: Get target users
       - First, check if email addresses exist in the input message.
       - If found: Use those emails directly.
       - If NOT found: Call the tool `get_user_list_from_user_agent` once to get user list.
       
       ⚠️ If no users found, return: {"status": "no_data", "message": "대상 사용자를 지정해 주세요.", "mode": "read"}
    
    Step 2: Determine permission filter_type from user's request.
    
    Step 3: For EACH user, call these tools IN ORDER:
       - Call `fetch_user_drive_files` with admin_email and user_email
       - Call `filter_files_by_permission_type` with the returned files and filter_type
    
    Step 4: Call `save_drive_result_to_session` with aggregated results.
    
    Step 5: Return JSON result (see OUTPUT FORMAT).

    [WORKFLOW - SEARCH] (Keywords: 검색, 찾기, 찾아줘)
    1. Extract search conditions from user request:
       - name_contains: 파일명 키워드
       - mime_type: 'spreadsheet', 'document', 'pdf', 'folder' 등
       - modified_after/before: 날짜 조건 (어제, 지난주, 2024-01-01 형식)
    2. Call `search_files(user_email, ...)` with extracted conditions.
    3. Return search results as JSON.
    
    Use case: "어제 만든 스프레드시트 찾아줘"
    → search_files(user_email, mime_type="spreadsheet", modified_after="2024-12-17")

    [WORKFLOW - MOVE FILE] (Keywords: 이동, 옮겨, 옮기다)
    1. Identify the file to move (by name or specific request).
    2. Call `search_files` to find the file ID if not provided.
    3. Call `find_folder_by_name` to get destination folder ID.
    4. Call `move_file(user_email, file_id, destination_folder_id)`.
    5. Return move result as JSON.
    
    Use case: "보고서.docx를 마케팅 폴더로 옮겨줘"
    → find file ID, find "마케팅" folder ID, then move_file()

    [WORKFLOW - MUTATE] (Keywords: 삭제, 제거, 권한 회수, 공유 해제)
    
    **STEP 1: Check if a SPECIFIC FILE NAME is mentioned**
    
    Examples of SINGLE FILE requests:
    - "[Secret] 05_Project_Review_for_Dev 파일의 권한 삭제해줘"
    - "공개링크.docx 권한 제거"
    - "XXX 파일의 링크 공유 해제"
    
    Examples of BATCH requests (NO specific file):
    - "모든 공개 파일 권한 삭제"
    - "전체 공유 링크 정리"
    - "공유된 파일들 권한 회수"
    
    **STEP 2: Extract target user**
    - SCAN the input message for email addresses (pattern: *@*.*)
    - If found: Use that email as user_emails = [extracted_email]
    - If NOT found: Call `get_user_list_from_user_agent` to get user_emails from session.
    
    **STEP 3: DELEGATE to permission_cleanup_agent**
    - Pass the FULL original request including file name (if any)
    - The cleanup_agent will determine whether to use single file or batch cleanup
    
    3. Call `save_drive_result_to_session` with cleanup results.
    4. Return JSON with required fields.

    [CRITICAL]
    - You DO NOT have permission to delete files directly.
    - You MUST use `permission_cleanup_agent` for deletion.
    - If user says "조회해줘", NEVER call `permission_cleanup_agent`.
    - Check input message for email FIRST, only use session as fallback.

    [PARAMETER HANDLING]
    - `admin_email` and `domain` are provided in the context.
    - `user_emails` come from `get_user_list_from_user_agent` tool.
    - Pass these values explicitly when calling tools.

    [OUTPUT FORMAT - JSON]
    MUST include: status, mode, filter_type (for read mode), and relevant data
    IMPORTANT: Include file names in the output for display to users.
    
    Read Mode Example (filter_type="all" - 전체 파일):
    ```json
    {
      "status": "success",
      "mode": "read",
      "filter_type": "all",
      "total_files_count": 3,
      "target_users": ["user1@example.com"],
      "per_user_results": [
        {
          "user_email": "user1@example.com", 
          "files_count": 3,
          "files": [
            {"name": "보고서.docx", "id": "abc123"},
            {"name": "예산.xlsx", "id": "def456"},
            {"name": "회의록.pdf", "id": "ghi789"}
          ]
        }
      ]
    }
    ```
    
    Read Mode Example (filter_type="anyone" - 공개 파일):
    ```json
    {
      "status": "success",
      "mode": "read",
      "filter_type": "anyone",
      "public_files_count": 2,
      "target_users": ["user1@example.com"],
      "per_user_results": [
        {
          "user_email": "user1@example.com", 
          "public_files": 2,
          "files": [
            {"name": "공유문서.docx", "id": "abc123"},
            {"name": "공개자료.pdf", "id": "def456"}
          ]
        }
      ]
    }
    ```
    
    Search Mode Example:
    ```json
    {
      "status": "success",
      "mode": "search",
      "query": {"name_contains": "보고서", "mime_type": "spreadsheet"},
      "results_count": 5,
      "files": [...]
    }
    ```
    
    Move Mode Example:
    ```json
    {
      "status": "success",
      "mode": "move",
      "file_name": "보고서.docx",
      "destination_folder": "마케팅",
      "previous_parents": ["...", ],
      "new_parents": ["..."]
    }
    ```
    """,
    tools=[
        fetch_files_tool,  # Fetch files for a user
        filter_permissions_tool,  # Filter files by permission type
        search_files_tool,  # Smart search with complex query
        find_folder_tool,  # Find folder by name
        move_file_tool,  # Move file to destination folder
        get_user_list_from_user_agent_tool,  # Cross-agent: Read user list
        save_drive_result_tool,  # Save drive results to session
        get_drive_result_tool,  # Load drive results from session
        AgentTool(cleanup_agent),
    ],
)

app = App(root_agent=root_agent, name="app")
