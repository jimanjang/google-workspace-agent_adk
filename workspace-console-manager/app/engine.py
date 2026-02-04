# app/engine.py

import time
import json
import logging
import asyncio
from typing import Dict, Any, List, Optional

from google.adk.agents import Agent
from google.adk.runners import Runner
from google.adk.sessions.in_memory_session_service import InMemorySessionService
from google.genai import types

from app.planner import run_planner
from app.session_manager import (
    save_session_data,
    get_session_data,
    check_kill_switch,
    get_cached_agents,
)
from app.cross_agent_tools import get_user_list_from_session

# 로깅 설정
logger = logging.getLogger("workspace_engine")
logger.setLevel(logging.INFO)

# --- 확인 응답 패턴 (Confirmation Response Patterns) ---
CONFIRMATION_PATTERNS = [
    # 한국어
    "조회해",
    "진행해",
    "해줘",
    "부탁해",
    "네",
    "응",
    "예",
    "그래",
    "좋아",
    "알겠어",
    "확인",
    "ㅇㅇ",
    "ㅇㅋ",
    "고고",
    "시작",
    "실행",
    "보여줘",
    # 영어
    "ok",
    "okay",
    "yes",
    "yep",
    "sure",
    "proceed",
    "go",
    "do it",
    "confirm",
    "show",
    "get",
    "run",
    "start",
    "execute",
]

NEGATION_PATTERNS = [
    "아니",
    "취소",
    "안할래",
    "괜찮아",
    "됐어",
    "no",
    "nope",
    "cancel",
    "stop",
    "nevermind",
]


def is_confirmation_response(text: str) -> bool:
    """
    짧은 확인성 응답인지 판별합니다.
    "조회해줘", "네", "OK" 같은 단답 응답 감지
    """
    text_lower = text.strip().lower()
    # 너무 긴 입력은 새로운 요청으로 간주
    if len(text_lower) > 30:
        return False
    return any(pattern in text_lower for pattern in CONFIRMATION_PATTERNS)


def is_negation_response(text: str) -> bool:
    """
    짧은 부정성 응답인지 판별합니다.
    "아니요", "취소", "cancel" 같은 응답 감지
    """
    text_lower = text.strip().lower()
    if len(text_lower) > 30:
        return False
    return any(pattern in text_lower for pattern in NEGATION_PATTERNS)


# --- [Prompt] LLM 기반 의도 분류기 ---
INTENT_CLASSIFIER_PROMPT = """
You are an Intent Classifier for a conversational AI system.

Given the agent's previous question and the user's current response, classify the user's intent.

[Intent Types]
- "confirm": User explicitly agrees to PROCEED with an ACTION (e.g., "네", "진행해", "해줘", "OK", "시작해", "분석해줘", "신고해줘")
- "cancel": User declines/cancels the action (e.g., "아니요", "취소", "다음에", "no thanks")
- "provide_info": User is answering a question or providing requested information
- "new_request": User is making a completely new/different request

[CRITICAL Classification Rules - FOLLOW THIS ORDER]
1. If the previous question asks for a CHOICE or OPTIONS (e.g., 기간, 날짜, 이메일 선택):
   - "어제", "어제 메일", "1번", "특정 기간" → "provide_info" (user is selecting an option)
   - Dates, email addresses, time periods → "provide_info"

2. If the previous question asks YES/NO or confirmation to proceed:
   - "네", "응", "진행해", "분석해줘", "해줘" → "confirm"
   - "아니요", "취소" → "cancel"

3. Short responses that EXPRESS AGREEMENT TO PROCEED → "confirm"
   - Keywords: "진행", "시작", "해줘", "OK", "yes", "분석", "신고"

4. Response contains specific data (dates, emails, numbers) → "provide_info"

5. Completely unrelated topic → "new_request"

[Examples]
- Q: "어떤 기간의 메일을 조회할까요?" A: "어제 메일" → "provide_info"
- Q: "스팸 분석을 진행할까요?" A: "진행해줘" → "confirm"
- Q: "이메일 주소를 알려주세요" A: "admin@test.com" → "provide_info"

[Previous Agent Question]
{previous_question}

[User Response]
{user_response}

[Output Format - JSON ONLY]
{{"intent": "confirm" | "cancel" | "new_request" | "provide_info"}}
"""

# --- [Prompt] 범용 파라미터 추출기 ---
CONTEXT_EXTRACTOR_PROMPT = """
You are a 'Parameter Extractor' for a workspace automation system.
Analyze the user's input and extract ALL meaningful entities or parameters into a JSON object.

[Extraction Rules]
1. **Context-Aware Email Extraction**:
   - If email is provided WITH dates or "어제"/"메일" keywords → Extract as `user_email` (mail context)
   - If email is provided WITH domain → Extract as `admin_email` (workspace admin context)
   - If only email with no context → Extract as `user_email`
2. **domain**: A domain name (e.g., "example.com") is mapped to `domain`.
3. **target_email** / **user_email**: Target user's email for operations (mail fetch, drive scan).

5. **Date extraction**: Extract dates in YYYY-MM-DD format.
   - `start_date`: Start date for date range queries
   - `end_date`: End date for date range queries
   - Convert formats like "2025/11/24" to "2025-11-24"
6. **CRITICAL: date_option for mail queries**:
   - If user says "어제", "어제 메일", "yesterday", "yesterday's mail" → `date_option: "yesterday"`
   - If user specifies a date range → `date_option: "period"` with `start_date` and `end_date`
7. **CRITICAL: Organization fields distinction**:
   - `org_unit_path`: Google Workspace OU path (e.g., /Sales, /Engineering, /조직단위경로). Keywords: "OU", "조직 단위", "org unit", "조직 경로"
   - `department`: User's department name (e.g., Sales, Engineering, 영업팀). Keywords: "부서", "department", "team", "팀"
   - ⚠️ These are DIFFERENT! "영업팀", "Support team", "마케팅 부서" → `department`, NOT org_unit_path
8. **Other keys**: `file_name`, `keyword`, etc.
9. If no parameters are found, return empty JSON `{}`.
10. Output MUST be valid JSON only. No markdown, no explanations.

[Examples]
Input: "dev.test@beta.netkillersoft.com, beta.netkillersoft.com"
Output: {"admin_email": "dev.test@beta.netkillersoft.com", "domain": "beta.netkillersoft.com"}

Input: "beta.netkillersoft.com 도메인에서 조회해줘"
Output: {"domain": "beta.netkillersoft.com"}

Input: "admin@test.com 계정으로 영업팀 사용자 찾아줘"
Output: {"admin_email": "admin@test.com", "department": "영업팀"}

Input: "/Sales OU에 있는 사용자 조회"
Output: {"org_unit_path": "/Sales"}

Input: "Support 부서 사용자 찾아줘"
Output: {"department": "Support"}

Input: "서포트 팀 유저 조회"
Output: {"department": "서포트"}

Input: "john@example.com 사용자의 드라이브 파일 조회해줘"
Output: {"user_email": "john@example.com"}

Input: "dev.test@beta.netkillersoft.com, 2025/11/24, 2025/12/03"
Output: {"user_email": "dev.test@beta.netkillersoft.com", "start_date": "2025-11-24", "end_date": "2025-12-03", "date_option": "period"}

Input: "2025-11-01부터 2025-11-30까지 메일 조회"
Output: {"start_date": "2025-11-01", "end_date": "2025-11-30", "date_option": "period"}

Input: "dev.test@beta.netkillersoft.com, 어제 메일"
Output: {"user_email": "dev.test@beta.netkillersoft.com", "date_option": "yesterday"}

Input: "어제 메일 조회해줘"
Output: {"date_option": "yesterday"}

Input: "그냥 진행해"
Output: {}
"""


class WorkspaceEngine:
    def __init__(self, model: str, remote_agents: Dict[str, Any]):
        self.model = model
        self.remote_agents = remote_agents

    # =================================================================
    # Formatting Helpers - 사용자 친화적 출력 생성
    # =================================================================
    def _format_user_result(self, step_result: Dict) -> str:
        """Format user-agent result for display"""
        users = step_result.get("users", [])
        count = step_result.get("count", len(users))
        message = step_result.get("message", "")
        query = step_result.get("query_condition", "")
        domain = step_result.get("domain", "")

        output = f"""
👥 사용자 조회 결과
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
🌐 도메인: {domain}
🔍 조회 조건: {query or "전체"}
📊 조회된 사용자 수: {count}명
"""

        if users:
            output += "\n📋 사용자 목록:\n"
            for idx, user in enumerate(users[:20], 1):  # 최대 20명까지 표시
                if isinstance(user, str):
                    output += f"  {idx}. {user}\n"
                elif isinstance(user, dict):
                    email = user.get("primaryEmail", user.get("email", "N/A"))
                    name = user.get("name", {}).get("fullName", "")
                    output += f"  {idx}. {email}"
                    if name:
                        output += f" ({name})"
                    output += "\n"

            if count > 20:
                output += f"  ... 외 {count - 20}명\n"

        output += "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"

        if message:
            output += f"💬 {message}\n"

        output += "세션에 저장되었습니다.\n"

        return output

    def _format_drive_result(self, step_result: Dict) -> str:
        """Format drive-agent result for display"""
        mode = step_result.get("mode", "read")
        status = step_result.get("status", "unknown")
        filter_type = step_result.get("filter_type", "anyone")
        target_users = step_result.get("target_users", [])
        per_user_results = step_result.get("per_user_results", [])

        if mode == "read":
            # filter_type에 따라 다른 레이블 사용
            filter_labels = {
                "all": ("전체 파일", "total_files_count", "files_count", "파일"),
                "anyone": (
                    "공개 링크",
                    "public_files_count",
                    "public_files",
                    "공개 파일",
                ),
                "domain": (
                    "도메인 공유",
                    "domain_files_count",
                    "domain_files",
                    "도메인 공유 파일",
                ),
                "external": (
                    "외부 공유",
                    "external_files_count",
                    "external_files",
                    "외부 공유 파일",
                ),
            }

            label_info = filter_labels.get(filter_type, filter_labels["anyone"])
            scan_type_label = label_info[0]
            count_key = label_info[1]
            user_count_key = label_info[2]
            file_label = label_info[3]

            files_count = step_result.get(
                count_key, step_result.get("public_files_count", 0)
            )

            output = f"""
📁 드라이브 스캔 결과
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
🔍 스캔 모드: {scan_type_label} 조회
📊 {scan_type_label} 파일 수: {files_count}개
👥 대상 사용자 수: {len(target_users)}명
"""

            if per_user_results:
                output += "\n📂 사용자별 결과:\n"
                for user_result in per_user_results[:10]:
                    email = user_result.get("user_email", "N/A")
                    user_files = user_result.get(
                        user_count_key,
                        user_result.get(
                            "public_files", user_result.get("files_count", 0)
                        ),
                    )
                    output += f"  \n• {email}: {file_label} {user_files}개\n"

                    # 파일 목록 표시 (최대 5개)
                    files = user_result.get("files", [])
                    if files:
                        output += "    📄 파일 목록:\n"
                        for file in files[:5]:
                            file_name = (
                                file.get("name", "알 수 없음")
                                if isinstance(file, dict)
                                else str(file)
                            )
                            output += f"    - {file_name}\n"
                        if len(files) > 5:
                            output += f"    ... 외 {len(files) - 5}개 파일\n"

                if len(per_user_results) > 10:
                    output += f"  ... 외 {len(per_user_results) - 10}명\n"

        elif mode == "search":
            query = step_result.get("query", {})
            results_count = step_result.get("results_count", 0)

            output = f"""
🔎 드라이브 검색 결과
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
📝 검색 조건: {query}
📊 검색된 파일 수: {results_count}개
"""

        elif mode == "move":
            file_name = step_result.get("file_name", "N/A")
            destination = step_result.get("destination_folder", "N/A")

            output = f"""
📦 드라이브 파일 이동 결과
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
📄 파일명: {file_name}
📂 이동 위치: {destination}
"""

        elif mode == "cleanup":
            removed = step_result.get("total_permissions_removed", 0)
            errors = step_result.get("total_errors", 0)

            output = f"""
🧹 드라이브 권한 정리 결과
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
🔧 작업 모드: 권한 삭제
🗑️ 삭제된 권한 수: {removed}개
⚠️ 오류 발생 수: {errors}개
👥 대상 사용자 수: {len(target_users)}명
"""

        else:  # 기타 모드
            output = f"""
📁 드라이브 작업 결과
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
🔧 모드: {mode}
"""

        output += "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        output += f"✅ 작업 완료 (상태: {status})\n"

        return output

    def _format_step_result(self, agent_name: str, step_result: Dict) -> str:
        """Format step result based on agent type"""
        if not isinstance(step_result, dict):
            return str(step_result)

        # need_info 또는 error 상태 처리
        status = step_result.get("status", "")
        if status in ["need_info", "error", "fail"]:
            message = step_result.get("message", "추가 정보가 필요합니다.")
            return f"⚠️ {message}"

        # Agent별 포맷팅
        if agent_name == "user_agent":
            result = self._format_user_result(step_result)
        elif agent_name == "drive_agent":
            result = self._format_drive_result(step_result)
        elif agent_name == "mail_agent":
            result = self._format_mail_result(step_result)
        else:
            # 기본 JSON 포맷팅
            result = f"**{agent_name} 결과**:\n```json\n{json.dumps(step_result, indent=2, ensure_ascii=False)}\n```"

        # 마크다운에서 줄바꿈을 렌더링하기 위해 \n을 공백 2개 + \n으로 변환
        # (마크다운에서 줄 끝에 공백 2개는 <br>로 렌더링됨)
        return result.replace("\n", "  \n")

    def _format_mail_result(self, step_result: Dict) -> str:
        """Format mail-agent result for display"""
        status = step_result.get("status", "unknown")

        # fetch_result가 있는 경우 (메일 조회 결과)
        fetch_result = step_result.get("fetch_result", {})
        if fetch_result:
            emails = fetch_result.get("emails", [])
            email_ids = fetch_result.get("email_ids", [])
            user_email = fetch_result.get("user_email", "N/A")

            output = f"""
📧 메일 조회 결과
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
👤 대상 사용자: {user_email}
📬 조회된 메일 수: {len(email_ids)}건
"""
            if emails:
                output += "\n📋 메일 목록:\n"
                for idx, email in enumerate(emails[:10], 1):
                    subject = email.get("subject", "(제목 없음)")
                    sender = email.get("from", "알 수 없음")
                    date = email.get("date", "")
                    output += f"  {idx}. 📩 {subject}\n"
                    output += f"      발신: {sender}\n"
                    if date:
                        output += f"      일시: {date}\n"

                if len(emails) > 10:
                    output += f"\n  ... 외 {len(emails) - 10}건\n"

            output += "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            return output

        # analysis_results가 있는 경우 (스팸 분석 결과)
        analysis_results = step_result.get("analysis_results", [])
        if analysis_results:
            high_risk_count = sum(
                1 for r in analysis_results if "high" in r.get("risk_level", "").lower()
            )
            spam_count = sum(
                1
                for r in analysis_results
                if "spam" in r.get("final_verdict", "").lower()
            )

            output = f"""
🔍 스팸 분석 결과
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
📊 분석된 메일: {len(analysis_results)}건
⚠️ 고위험 메일: {high_risk_count}건
🚫 스팸 판정: {spam_count}건
"""
            if analysis_results:
                output += "\n📋 분석 결과:\n"
                for idx, result in enumerate(analysis_results[:5], 1):
                    subject = result.get("subject", "(제목 없음)")
                    risk = result.get("risk_level", "N/A")
                    verdict = result.get("final_verdict", "N/A")
                    risk_emoji = (
                        "🔴"
                        if "high" in risk.lower()
                        else "🟡" if "medium" in risk.lower() else "🟢"
                    )
                    output += f"  {idx}. {risk_emoji} {subject}\n"
                    output += f"      위험도: {risk} | 판정: {verdict}\n"

                if len(analysis_results) > 5:
                    output += f"\n  ... 외 {len(analysis_results) - 5}건\n"

            output += "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            return output

        # 기본 포맷
        message = step_result.get("message", "")
        if message:
            return f"📧 {message}"

        return f"📧 메일 작업 완료 (상태: {status})"

    async def _extract_context_via_llm(
        self, text: str, expected_keys: list[str] = None
    ) -> Dict[str, Any]:
        """
        LLM을 사용하여 사용자 입력에서 유의미한 파라미터(Context)를 추출합니다.

        Args:
            text: 사용자 입력 텍스트
            expected_keys: (Optional) 이전 대화에서 요청된 파라미터 키 목록.
                           예: ["admin_email", "domain"]
        """
        try:
            # Build dynamic prompt with hint if expected_keys provided
            prompt = CONTEXT_EXTRACTOR_PROMPT
            if expected_keys:
                hint = f"""
                    [IMPORTANT CONTEXT FROM PREVIOUS TURN]
                    The system previously asked for the following parameters: {', '.join(expected_keys)}.
                    The user's input below is likely providing these values.
                    **Prioritize mapping user input to these keys**: {', '.join(expected_keys)}.

                    User Input: "{text}"
                """
                prompt = f"{CONTEXT_EXTRACTOR_PROMPT}\n{hint}"
                logger.info(f"🔑 Context Extractor Hint: expected_keys={expected_keys}")

            # 1. 추출 전용 초경량 Agent 생성
            extractor_agent = Agent(
                name="ctx_extractor",
                model=self.model,
                instruction=prompt,
            )

            # 2. 독립 세션 및 Runner 생성 (메인 세션 오염 방지)
            session_service = InMemorySessionService()
            temp_sid = f"extract_{int(time.time())}"
            await session_service.create_session(
                app_name="extract", user_id="sys", session_id=temp_sid
            )

            runner = Runner(
                agent=extractor_agent,
                app_name="extract",
                session_service=session_service,
            )

            # 3. 실행
            input_msg = types.Content(role="user", parts=[types.Part(text=text)])
            final_text = ""

            async for event in runner.run_async(
                user_id="sys", session_id=temp_sid, new_message=input_msg
            ):
                if event.author != "user" and event.content:
                    if hasattr(event.content, "parts") and event.content.parts:
                        for part in event.content.parts:
                            if hasattr(part, "text") and part.text:
                                final_text += part.text
                    elif hasattr(event.content, "text"):
                        final_text += event.content.text

            # 4. JSON 파싱
            if "```" in final_text:
                final_text = (
                    final_text.replace("```json", "").replace("```", "").strip()
                )

            params = json.loads(final_text)

            if params:
                logger.info(f"🧩 Extracted Parameters: {params}")
            return params

        except Exception as e:
            logger.warning(f"⚠️ Context extraction failed: {e}")
            return {}

    async def _classify_intent_via_llm(
        self, user_response: str, previous_question: str
    ) -> str:
        """
        LLM을 사용하여 사용자 응답의 의도를 분류합니다.

        Args:
            user_response: 사용자의 현재 응답
            previous_question: 에이전트가 이전에 물어본 질문

        Returns:
            "confirm" | "cancel" | "new_request" | "provide_info"
        """
        try:
            # 프롬프트 생성
            prompt = INTENT_CLASSIFIER_PROMPT.format(
                previous_question=previous_question, user_response=user_response
            )

            # 분류 전용 초경량 Agent 생성
            classifier_agent = Agent(
                name="intent_classifier",
                model=self.model,
                instruction=prompt,
            )

            # 독립 세션 생성
            session_service = InMemorySessionService()
            temp_sid = f"classify_{int(time.time())}"
            await session_service.create_session(
                app_name="classify", user_id="sys", session_id=temp_sid
            )

            runner = Runner(
                agent=classifier_agent,
                app_name="classify",
                session_service=session_service,
            )

            # 실행
            input_msg = types.Content(
                role="user",
                parts=[types.Part(text=f"Classify this response: {user_response}")],
            )
            final_text = ""

            async for event in runner.run_async(
                user_id="sys", session_id=temp_sid, new_message=input_msg
            ):
                if event.author != "user" and event.content:
                    if hasattr(event.content, "parts") and event.content.parts:
                        for part in event.content.parts:
                            if hasattr(part, "text") and part.text:
                                final_text += part.text
                    elif hasattr(event.content, "text"):
                        final_text += event.content.text

            # JSON 파싱
            if "```" in final_text:
                final_text = (
                    final_text.replace("```json", "").replace("```", "").strip()
                )

            result = json.loads(final_text)
            intent = result.get("intent", "new_request")

            logger.info(f"🧠 LLM Intent Classification: '{user_response}' -> {intent}")
            return intent

        except Exception as e:
            logger.warning(f"⚠️ Intent classification failed: {e}")
            # 실패 시 기본값: 새 요청으로 간주
            return "new_request"

    def _check_required_arguments(
        self, agent_name: str, context: Dict[str, Any], step_input: Dict[str, Any]
    ) -> List[str]:
        """
        에이전트 실행 전 필수 인자가 존재하는지 검증하고 누락된 필드 목록을 반환합니다.

        Args:
            agent_name: 실행할 에이전트 이름
            context: 현재 세션의 글로벌 컨텍스트 + 이전 단계 결과 (step_context_data)
            step_input: Planner가 생성한 해당 단계의 입력값

        Returns:
            List[str]: 누락된 필드 목록 (비어있으면 모든 필수 인자 존재)
        """
        missing_fields = []

        # 1. User & Drive Agent: admin_email, domain 필수
        if agent_name in ["user_agent", "drive_agent"]:
            if not context.get("admin_email"):
                missing_fields.append("관리자 이메일(admin_email)")
            if not context.get("domain"):
                missing_fields.append("도메인(domain)")

        # 2. Mail Agent: 모드별 검증
        elif agent_name == "mail_agent":
            mode = step_input.get("mode", "fetch")

            if mode == "fetch":
                # (1) 대상 유저 이메일 확인
                user_email = (
                    context.get("user_email")
                    or step_input.get("user_email")
                    or context.get("admin_email")  # admin을 대상으로 할 경우 대비
                )
                if not user_email:
                    missing_fields.append("대상 사용자 이메일(user_email)")

                # (2) 기간 설정 확인
                date_option = context.get("date_option") or step_input.get(
                    "date_option"
                )
                has_specific_date = (
                    step_input.get("start_date")
                    or context.get("start_date")
                    or context.get("date")
                )

                if not date_option and not has_specific_date:
                    missing_fields.append("기간 설정(어제 또는 특정 기간)")

            # analyze 모드: Planner가 fetch → analyze 순서를 보장하고,
            # mail_agent는 자체 세션에서 fetch 결과를 읽으므로 Engine에서 검증 불필요
            # elif mode == "analyze":
            #     pass  # mail_agent 내부에서 처리

        return missing_fields

    async def _run_remote_with_retry(
        self, agent: Any, payload: Dict, retries: int = 2
    ) -> Dict:
        """
        Remote Agent를 Runner로 감싸서 실행하고 결과를 받아옵니다.
        """
        # ⭐ FIX: Convert payload to natural language format for ADK agent understanding
        # ADK agents cannot parse raw JSON - they need human-readable context
        task_description = payload.get(
            "task_description", payload.get("query", "Execute the task")
        )
        # ⭐ FIX: Fallback for admin_email - try multiple possible keys
        admin_email = (
            payload.get("admin_email")
            or payload.get("email")
            or payload.get("user_key")
            or ""
        )
        domain = payload.get("domain", "")

        # Build natural language message with explicit parameters
        message_lines = [task_description]

        if admin_email:
            message_lines.append(f"관리자 이메일: {admin_email}")
        if domain:
            message_lines.append(f"도메인: {domain}")

        # Add any other relevant context
        for key, value in payload.items():
            if key not in [
                "session_id",
                "admin_email",
                "domain",
                "task_description",
                "query",
                "_updated_at",
                "users",  # 전체 유저 객체 리스트는 너무 커서 제외
            ]:
                if value:
                    # user_emails 리스트는 중요하므로 포함
                    if key == "user_emails" and isinstance(value, list):
                        message_lines.append(
                            f"조회된 유저 이메일 목록: {', '.join(value[:10])}"
                        )
                        if len(value) > 10:
                            message_lines.append(f"  (외 {len(value) - 10}명)")
                    elif not isinstance(value, (dict, list)):
                        message_lines.append(f"{key}: {value}")

        user_message_text = "\n".join(message_lines)
        logger.info(f"📝 Constructed message for {agent.name}:\n{user_message_text}")

        for attempt in range(retries + 1):
            try:
                logger.info(
                    f"🚀 Calling Remote Agent: {agent.name} (Attempt {attempt+1})"
                )

                # 격리된 임시 세션 생성
                session_service = InMemorySessionService()
                temp_session_id = f"remote_{agent.name}_{int(time.time())}"
                await session_service.create_session(
                    app_name="engine_client",
                    user_id="engine_user",
                    session_id=temp_session_id,
                )

                runner = Runner(
                    agent=agent,
                    app_name="engine_client",
                    session_service=session_service,
                )

                # ⭐ FIX: 세션 ID를 메시지 시작 부분에 시스템 메타데이터로 배치
                # LLM이 파일 이름과 세션 ID를 연결하는 문제 방지
                session_id_from_payload = payload.get("session_id", "")

                if session_id_from_payload:
                    # 세션 ID를 메시지 시작 부분에 별도 줄로 배치
                    full_message = f"[SYSTEM:SESSION_ID={session_id_from_payload}]\n---\n{user_message_text}"
                    logger.info(
                        f"Sending to {agent.name} with session_id: {session_id_from_payload}"
                    )
                else:
                    full_message = user_message_text

                # 단일 파트로 전송하여 LLM의 파트 연결 문제 방지
                message_parts = [types.Part(text=full_message)]

                input_message = types.Content(role="user", parts=message_parts)

                final_text = ""

                async for event in runner.run_async(
                    user_id="engine_user",
                    session_id=temp_session_id,
                    new_message=input_message,
                ):
                    if event.author != "user" and event.content:
                        if hasattr(event.content, "parts") and event.content.parts:
                            for part in event.content.parts:
                                if hasattr(part, "text") and part.text:
                                    final_text += part.text
                        elif hasattr(event.content, "text") and event.content.text:
                            final_text += event.content.text

                if "```" in final_text:
                    final_text = (
                        final_text.replace("```json", "").replace("```", "").strip()
                    )

                # 빈 응답 = 에이전트 연결 실패로 간주
                if not final_text or final_text.strip() == "":
                    logger.error(
                        f"❌ Empty response from {agent.name} - likely connection failure"
                    )
                    return {
                        "status": "error",
                        "code": "AGENT_UNREACHABLE",
                        "message": f"'{agent.name}' 에이전트와 연결되지 않았습니다. 에이전트가 실행 중인지 확인해주세요.",
                        "agent_name": agent.name,
                    }

                # 결과 파싱 시도
                try:
                    return json.loads(final_text)
                except json.JSONDecodeError:
                    # JSON이 아니면 정보 부족(질문)으로 간주
                    return {
                        "status": "need_info",
                        "message": final_text,
                        "raw_response": True,
                    }

            except Exception as e:
                error_type = type(e).__name__
                error_str = str(e)

                # 연결 관련 오류 식별
                connection_error_keywords = [
                    "Connection refused",
                    "ConnectionRefused",
                    "ConnectError",
                    "Connection reset",
                    "No route to host",
                    "Name or service not known",
                    "Failed to establish",
                    "AgentCardResolutionError",  # ADK agent card fetch failure
                    "HTTP Error 503",  # Service unavailable
                    "All connection attempts failed",
                ]

                timeout_error_keywords = [
                    "timed out",
                    "TimeoutError",
                    "ReadTimeout",
                    "ConnectTimeout",
                ]

                is_connection_error = any(
                    kw.lower() in error_str.lower() for kw in connection_error_keywords
                )
                is_timeout_error = any(
                    kw.lower() in error_str.lower() for kw in timeout_error_keywords
                )

                if is_connection_error:
                    logger.error(
                        f"❌ Agent connection failed: {agent.name} - {error_str}"
                    )
                    return {
                        "status": "error",
                        "code": "AGENT_UNREACHABLE",
                        "message": f"'{agent.name}' 에이전트에 연결할 수 없습니다. 에이전트가 실행 중인지 확인해주세요.",
                        "agent_name": agent.name,
                        "original_error": error_str,
                    }

                if is_timeout_error:
                    logger.error(f"⏱️ Agent timeout: {agent.name} - {error_str}")
                    return {
                        "status": "error",
                        "code": "AGENT_TIMEOUT",
                        "message": f"'{agent.name}' 에이전트 응답 대기 시간이 초과되었습니다.",
                        "agent_name": agent.name,
                        "original_error": error_str,
                    }

                # 기타 오류 - 재시도 로직
                logger.warning(
                    f"⚠️ Agent call failed (attempt {attempt+1}/{retries+1}): {e}"
                )
                if attempt == retries:
                    # 모든 재시도 실패 시 에러 dict 반환 (예외 발생 대신)
                    return {
                        "status": "error",
                        "code": "AGENT_ERROR",
                        "message": f"'{agent.name}' 에이전트 실행 중 오류가 발생했습니다: {error_str}",
                        "agent_name": agent.name,
                        "original_error": error_str,
                    }
                await asyncio.sleep(2**attempt)

    async def handle(self, session_id: str, user_request: str) -> Dict:
        """
        메인 실행 핸들러: 컨텍스트 관리 -> Planner -> 실행 -> 결과 반환
        """
        check_kill_switch()
        logger.info(f"🏁 Engine Started: {user_request}")

        # =================================================================
        # 0. Confirmation Response Detection (확인 응답 감지)
        # =================================================================
        last_workflow_result = get_session_data(session_id, "workflow", "result")
        pending_action = get_session_data(session_id, "workflow", "pending_action")

        # 이전 턴이 need_info 또는 need_confirmation 상태이고, pending_action이 있다면
        if (
            last_workflow_result
            and last_workflow_result.get("status") in ["need_info", "need_confirmation"]
            and pending_action
        ):
            previous_question = pending_action.get("message", "")

            # 1차: 패턴 매칭 (빠름)
            if is_confirmation_response(user_request):
                logger.info(
                    f"✅ [Pattern] Confirmation detected! Resuming pending action..."
                )

                # ⭐ NEW: next_action이 있으면 Planner 우회하고 바로 해당 액션 실행
                next_action = pending_action.get("next_action")
                if next_action:
                    logger.info(f"🚀 Direct execution of next_action: {next_action}")
                    # 해당 에이전트로 직접 요청 (Planner 우회)
                    agent_name = pending_action.get("agent", "mail_agent")
                    step_context = pending_action.get("step_context_data", {})
                    saved_context = (
                        get_session_data(session_id, "workflow", "global_context") or {}
                    )

                    agent = self.remote_agents.get(agent_name)
                    if agent:
                        payload = {
                            "session_id": session_id,
                            "task_description": f"{next_action} 실행",
                            "action": next_action,
                            **step_context,
                            **saved_context,
                        }
                        save_session_data(
                            session_id, "workflow", "pending_action", None
                        )

                        step_result = await self._run_remote_with_retry(
                            agent, payload, 2
                        )

                        # 결과 처리
                        user_message = self._format_step_result(agent_name, step_result)
                        return {
                            "session_id": session_id,
                            "status": step_result.get("status", "completed"),
                            "message": user_message,
                            "output": step_result,
                        }

                user_request = pending_action.get("pending_query", user_request)
                save_session_data(session_id, "workflow", "pending_action", None)
            elif is_negation_response(user_request):
                logger.info(
                    "❌ [Pattern] Negation detected! Cancelling pending action."
                )
                save_session_data(session_id, "workflow", "pending_action", None)
                return {
                    "session_id": session_id,
                    "status": "cancelled",
                    "message": "작업이 취소되었습니다.",
                }
            # 2차: 짧은 응답인데 패턴 매칭 실패 → LLM 분류 (폴백)
            elif len(user_request.strip()) < 50:
                logger.info(
                    f"🧠 [LLM Fallback] Classifying ambiguous response: '{user_request}'"
                )
                intent = await self._classify_intent_via_llm(
                    user_request, previous_question
                )

                if intent == "confirm":
                    logger.info(
                        f"✅ [LLM] Confirmation detected! Resuming pending action..."
                    )
                    user_request = pending_action.get("pending_query", user_request)
                    save_session_data(session_id, "workflow", "pending_action", None)
                elif intent == "cancel":
                    logger.info(
                        "❌ [LLM] Negation detected! Cancelling pending action."
                    )
                    save_session_data(session_id, "workflow", "pending_action", None)
                    return {
                        "session_id": session_id,
                        "status": "cancelled",
                        "message": "작업이 취소되었습니다.",
                    }
                # "new_request" 또는 "provide_info"는 기존 로직으로 진행

        # =================================================================
        # 1. Context Management (파라미터 추출 및 병합)
        # =================================================================

        # 1-0. Check if previous turn was need_info -> extract expected_keys hint
        expected_keys = None
        if last_workflow_result and last_workflow_result.get("status") in [
            "need_info",
            "stopped",
            "error",
            "fail",
        ]:
            # Parse expected keys from the message
            message = last_workflow_result.get("message", "")
            # Common patterns: "admin_email and domain are required"
            if "admin_email" in message.lower():
                expected_keys = expected_keys or []
                expected_keys.append("admin_email")
            if "domain" in message.lower():
                expected_keys = expected_keys or []
                expected_keys.append("domain")
            if expected_keys:
                logger.info(
                    f"🔑 Detected need_info hint: expected_keys={expected_keys}"
                )

        # 1-1. LLM을 통해 현재 발화에서 파라미터 추출 (with hint)
        new_context = await self._extract_context_via_llm(user_request, expected_keys)

        # 1-2. 기존 세션 컨텍스트 로드
        saved_context = get_session_data(session_id, "workflow", "global_context") or {}

        # ⭐ NEW: pending_action에 저장된 컨텍스트 복원 (info 또는 confirmation 대기 상태)
        pending_context = {}
        pending_step_context = {}
        if pending_action and pending_action.get("waiting_for") in [
            "info",
            "confirmation",
        ]:
            pending_context = pending_action.get("context", {})
            pending_step_context = pending_action.get("step_context_data", {})
            if pending_context:
                logger.info(
                    f"🔄 Restoring context from pending_action: {list(pending_context.keys())}"
                )
            if pending_step_context:
                logger.info(
                    f"🔄 Restoring step_context_data from pending_action: {list(pending_step_context.keys())}"
                )

        # 1-3. 병합 (기존 값 + pending_action 컨텍스트 + 새로운 값)
        final_context = {**saved_context, **pending_context, **new_context}

        # 1-4. 업데이트된 컨텍스트 저장 (영구 유지)
        if new_context or pending_context:
            save_session_data(session_id, "workflow", "global_context", final_context)
            logger.info(f"Updated Global Context: {final_context}")

        # =================================================================
        # 2. Intent Recovery (의도 복원)
        # =================================================================

        last_workflow_result = get_session_data(session_id, "workflow", "result")
        current_query = user_request
        recovered_step_context = {}  # ⭐ 복원된 step_context_data

        # 이전 상태가 'need_info'였고, 이번에 유의미한 파라미터가 들어왔다면?
        if (
            last_workflow_result
            and last_workflow_result.get("status") in ["need_info", "stopped"]
            and new_context
        ):

            # ⭐ FIX: Prioritize pending_action.original_request over workflow/state
            # When ask_user mode, the current request is saved in pending_action, not workflow/state
            if pending_action and pending_action.get("original_request"):
                original_request = pending_action.get("original_request")
                logger.info(
                    f"[Intent Recovery] Using pending_action.original_request: {original_request}"
                )
                workflow_state = {}  # pending_action 사용 시 workflow_state 무시
            else:
                workflow_state = get_session_data(session_id, "workflow", "state") or {}
                original_request = workflow_state.get("request", "")
                logger.info(
                    f"[Intent Recovery] Using workflow_state.request: {original_request}"
                )
            # ⭐ 이전 워크플로우에서 쌓인 step_context_data 복원
            recovered_step_context = workflow_state.get("step_context_data", {})
            if recovered_step_context:
                logger.info(
                    f"🔄 Recovered step_context_data: {list(recovered_step_context.keys())}"
                )

            if original_request:
                logger.info(
                    f"🔄 Merging Context: '{original_request}' + extracted params"
                )
                # Planner에게 "원래 하려던 것 + 새로 받은 정보"를 합쳐서 전달
                current_query = f"{original_request}. (Updated Info: {json.dumps(new_context, ensure_ascii=False)})"

        # =================================================================
        # 3. Planning (with Cache Context)
        # =================================================================

        # 캐시된 에이전트 확인
        cached_agents = get_cached_agents(session_id)
        if cached_agents:
            logger.info(f"📦 [CACHE] Found cached data from: {cached_agents}")

        # ⭐ 글로벌 credentials 검사 제거됨
        # 각 에이전트별 필수 인자는 Step 레벨에서 _check_required_arguments()로 검증
        # - user_agent, drive_agent: admin_email, domain
        # - mail_agent: user_email, date_option

        plan = await run_planner(
            self.model, current_query, cached_agents, session_context=final_context
        )

        # Planner가 되묻기 모드(ask_user)를 반환한 경우
        if plan.get("execution_mode") == "ask_user":
            # ⭐ Pending Action 저장: 사용자가 추가 정보 제공 시 context 복원을 위해 저장
            save_session_data(
                session_id,
                "workflow",
                "pending_action",
                {
                    "original_request": user_request,
                    "pending_query": current_query,
                    "message": plan.get("message"),
                    "waiting_for": "info",  # confirmation이 아닌 info 대기
                    "context": final_context,  # ⭐ NEW: 컨텍스트 저장
                    "intent": plan.get(
                        "intent", ""
                    ),  # ⭐ NEW: 의도 저장 (메일인지, 드라이브인지 등)
                },
            )
            logger.info(
                f"💾 Saved pending_action with context: {list(final_context.keys())}"
            )
            return {
                "session_id": session_id,
                "status": "need_info",
                "message": plan.get("message", "구체적인 작업을 말씀해 주세요."),
            }

        # 상태 저장 (Running)
        save_session_data(
            session_id,
            "workflow",
            "state",
            {
                "status": "running",
                "request": current_query,  # 복원된 쿼리 저장
                "plan": plan,
            },
        )

        results = []
        # ⭐ Intent Recovery 시 이전 step_context_data 복원
        step_context_data = (
            recovered_step_context.copy() if recovered_step_context else {}
        )

        # =================================================================
        # 4. Execution Loop
        # =================================================================

        steps = plan.get("steps", [])
        for i, step in enumerate(steps):
            agent_name = step.get("agent")
            agent = self.remote_agents.get(agent_name)

            if not agent:
                msg = f"Unknown agent: {agent_name}"
                logger.error(msg)
                return {"status": "error", "message": msg}

            # ⭐ NEW: 필수 인자 검증 (Step 레벨)
            # step_context_data도 포함하여 이전 단계 결과 확인 가능하게
            step_input = step.get("input", {})
            merged_context = {**final_context, **step_context_data}
            missing_fields = self._check_required_arguments(
                agent_name, merged_context, step_input
            )

            if missing_fields:
                missing_msg = (
                    f"⚠️ {agent_name} 실행을 위해 다음 정보가 필요합니다:\n"
                    + "\n".join(f"  • {f}" for f in missing_fields)
                )
                logger.info(
                    f"🔐 [VALIDATION] Missing required arguments: {missing_fields}"
                )

                # Pending Action 저장하여 정보 수집 후 재개
                save_session_data(
                    session_id,
                    "workflow",
                    "pending_action",
                    {
                        "original_request": user_request,
                        "pending_query": current_query,
                        "message": missing_msg,
                        "waiting_for": "info",
                        "context": final_context,
                        "current_step": i,
                    },
                )

                return {
                    "session_id": session_id,
                    "status": "need_info",
                    "message": missing_msg,
                }

            # [Payload 구성]
            # 1. Session ID
            # 2. 이전 단계 결과 (step_context_data)
            # 3. Planner가 지정한 Input
            # 4. ⭐ Global Context (admin_email, domain 등 강제 주입) ⭐
            payload = {
                "session_id": session_id,
                "task_description": step.get(
                    "description", f"Execute {agent_name} task"
                ),  # ⭐ Task description
                **step_context_data,
                **step_input,
                **final_context,
            }

            try:
                # Remote Agent 실행
                step_result = await self._run_remote_with_retry(agent, payload, 2)

                # === 🛑 단락 평가 (Short-Circuit) ===
                should_stop = False
                stop_reason = ""
                stop_message = ""

                if isinstance(step_result, dict):
                    status = step_result.get("status", "unknown")
                    error_code = step_result.get("code", "")

                    # 명시적 중단 신호 - error 상태는 코드별로 세분화
                    if status == "error":
                        should_stop = True
                        stop_reason = error_code or "error"
                        stop_message = step_result.get(
                            "message", "오류가 발생했습니다."
                        )
                        logger.error(
                            f"❌ Step {i} error: [{error_code}] {stop_message}"
                        )
                    elif status in ["need_info", "fail", "ask_user", "no_data"]:
                        should_stop = True
                        stop_reason = status
                        stop_message = step_result.get(
                            "message", "작업을 계속할 수 없습니다."
                        )

                    # ⭐ NEW: next_action 필드 처리
                    # Agent가 next_action을 반환하면 pending_action으로 저장
                    next_action = step_result.get("next_action")
                    logger.info(f"Step {i} result: {step_result}")
                    logger.info(f"Next action: {next_action}")
                    if next_action and isinstance(next_action, dict):
                        action = next_action.get("action")
                        requires_confirmation = next_action.get(
                            "requires_confirmation", False
                        )
                        confirmation_message = next_action.get(
                            "confirmation_message", ""
                        )

                        # ⭐ NEW: mail_agent fetch 결과 0건이면 confirmation 건너뜀
                        if agent_name == "mail_agent" and action == "analyze":
                            # email_count 또는 emails 배열 길이로 확인
                            data = step_result.get("data", {})
                            email_count = (
                                data.get("email_count")
                                or len(data.get("emails", []))
                                or len(data.get("email_ids", []))
                            )
                            if email_count == 0:
                                logger.info(
                                    f"📭 [SKIP CONFIRMATION] No emails to analyze, skipping confirmation"
                                )
                                requires_confirmation = False

                        if action and requires_confirmation:

                            # 사용자 확인이 필요한 다음 액션이 있음
                            logger.info(
                                f"📌 Next action detected: {action} (requires_confirmation={requires_confirmation})"
                            )

                            # pending_action 저장
                            save_session_data(
                                session_id,
                                "workflow",
                                "pending_action",
                                {
                                    "original_request": current_query,
                                    "pending_query": f"{action} 진행",  # 다음 액션 쿼리
                                    "next_action": action,
                                    "message": confirmation_message
                                    or step_result.get("message", ""),
                                    "waiting_for": "confirmation",
                                    "step_context_data": step_context_data,
                                    "current_step": i,
                                    "agent": agent_name,
                                },
                            )
                            logger.info(
                                f"💾 Saved pending_action for next_action: {action}"
                            )

                            # 메시지에 확인 요청 추가
                            should_stop = True
                            stop_reason = "need_confirmation"
                            stop_message = (
                                step_result.get("message", "")
                                + "\n\n"
                                + confirmation_message
                            )

                    # ⭐ FALLBACK: mail_agent fetch 성공 후 next_action이 없어도 확인 메시지 표시
                    if agent_name == "mail_agent" and not should_stop:
                        # 여러 가능한 위치에서 email_ids 추출 시도
                        email_ids = (
                            step_result.get("email_ids")
                            or step_result.get("fetch_result", {}).get("email_ids")
                            or step_result.get("data", {}).get("email_ids")
                            or []
                        )
                        # email_count도 fallback으로 확인
                        email_count = (
                            step_result.get("email_count")
                            or step_result.get("data", {}).get("email_count")
                            or len(email_ids)
                        )

                        # ⭐ 추가 fallback: 메시지 텍스트에서 "N건" 패턴 파싱
                        if email_count == 0:
                            import re

                            message = step_result.get("message", "")
                            # "5건", "메일 5건", "5 emails" 등의 패턴 매칭
                            count_match = re.search(r"(\d+)\s*건", message)
                            if not count_match:
                                count_match = re.search(
                                    r"(\d+)\s*emails?", message, re.IGNORECASE
                                )
                            if count_match:
                                email_count = int(count_match.group(1))
                                logger.info(
                                    f"📧 [FALLBACK] Parsed email count from message: {email_count}"
                                )

                        # fetch 결과가 있고, next_action이 처리되지 않았으면 fallback
                        if email_count > 0 and not step_result.get("next_action"):
                            logger.info(
                                f"📧 [FALLBACK] mail_agent returned {email_count} emails without next_action, adding confirmation"
                            )

                            # pending_action 저장
                            save_session_data(
                                session_id,
                                "workflow",
                                "pending_action",
                                {
                                    "original_request": current_query,
                                    "pending_query": "스팸 분석 진행",
                                    "next_action": "analyze",
                                    "message": "스팸 분석을 진행할까요?",
                                    "waiting_for": "confirmation",
                                    "step_context_data": step_context_data,
                                    "current_step": i,
                                    "agent": agent_name,
                                },
                            )

                            should_stop = True
                            stop_reason = "need_confirmation"
                            stop_message = (
                                step_result.get("message", "")
                                + "\n\n스팸 분석을 진행할까요?"
                            )

                    # ⭐ FALLBACK: mail_agent analyze 완료 후 high_risk 있으면 report 확인
                    step_input = step.get("input", {})
                    step_mode = step_input.get("mode", "")
                    step_action = step_input.get("action", "")

                    if agent_name == "mail_agent" and not should_stop:
                        if step_mode == "analyze" or step_action == "analyze":
                            # 분석 결과에서 high_risk_count 확인
                            data = step_result.get("data", {})
                            high_risk_count = data.get("high_risk_count", 0)

                            # 메시지에서 고위험 개수 파싱 fallback
                            if high_risk_count == 0:
                                import re

                                message = step_result.get("message", "")
                                match = re.search(
                                    r"고위험.*?(\d+)개|(\d+)개.*?고위험|(\d+)\s*high",
                                    message,
                                    re.IGNORECASE,
                                )
                                if match:
                                    high_risk_count = int(
                                        match.group(1)
                                        or match.group(2)
                                        or match.group(3)
                                    )

                            if high_risk_count > 0 and not step_result.get(
                                "next_action"
                            ):
                                logger.info(
                                    f"🚨 [FALLBACK] mail_agent analyze found {high_risk_count} HIGH risk emails, adding report confirmation"
                                )

                                # pending_action 저장
                                save_session_data(
                                    session_id,
                                    "workflow",
                                    "pending_action",
                                    {
                                        "original_request": current_query,
                                        "pending_query": "스팸 신고 진행",
                                        "next_action": "report",
                                        "message": f"고위험 스팸 메일 {high_risk_count}개를 신고할까요?",
                                        "waiting_for": "confirmation",
                                        "step_context_data": step_context_data,
                                        "current_step": i,
                                        "agent": agent_name,
                                    },
                                )

                                should_stop = True
                                stop_reason = "need_confirmation"
                                stop_message = (
                                    step_result.get("message", "")
                                    + f"\n\n고위험 스팸 메일 {high_risk_count}개를 신고할까요?"
                                )

                    # === 에이전트별 0건 데이터 처리 (다음 단계가 있을 때만) ===

                    if not should_stop and i < len(steps) - 1:

                        # User Agent: 조회된 사용자가 0명일 때
                        if agent_name == "user_agent":
                            users = step_result.get("users", [])
                            count = step_result.get(
                                "count", len(users) if isinstance(users, list) else 0
                            )
                            if count == 0:
                                should_stop = True
                                stop_reason = "no_data"
                                query_condition = step_result.get(
                                    "query_condition", "조건"
                                )
                                stop_message = f"'{query_condition}'에 해당하는 사용자가 없어 후속 작업을 수행할 수 없습니다."

                        # Drive Agent: 조회된 파일이 0개일 때
                        elif agent_name == "drive_agent":
                            mode = step_result.get("mode", "read")
                            if mode == "read":
                                filter_type = step_result.get("filter_type", "anyone")
                                count_keys = {
                                    "all": "total_files_count",
                                    "anyone": "public_files_count",
                                    "domain": "domain_files_count",
                                    "external": "external_files_count",
                                }
                                count_key = count_keys.get(
                                    filter_type, "public_files_count"
                                )
                                files_count = step_result.get(count_key, 0)
                                if files_count == 0:
                                    # 파일 0건은 정상 결과이므로 중단하지 않음 (다음 단계가 cleanup일 때만 중단)
                                    next_step = (
                                        steps[i + 1] if i + 1 < len(steps) else None
                                    )
                                    if (
                                        next_step
                                        and next_step.get("input", {}).get("mode")
                                        == "cleanup"
                                    ):
                                        should_stop = True
                                        stop_reason = "no_data"
                                        stop_message = (
                                            "정리할 대상 파일이 없어 작업을 완료합니다."
                                        )

                        # Mail Agent: 조회된 메일이 0건일 때
                        elif agent_name == "mail_agent":
                            fetch_result = step_result.get("fetch_result", {})
                            email_ids = fetch_result.get("email_ids", [])
                            if isinstance(email_ids, list) and len(email_ids) == 0:
                                # 다음 단계가 analyze인 경우에만 중단
                                next_step = steps[i + 1] if i + 1 < len(steps) else None
                                if (
                                    next_step
                                    and next_step.get("input", {}).get("mode")
                                    == "analyze"
                                ):
                                    should_stop = True
                                    stop_reason = "no_data"
                                    stop_message = (
                                        "조회된 메일이 없어 분석을 진행할 수 없습니다."
                                    )

                if should_stop:
                    logger.warning(f"✋ Pipeline Stopped at Step {i}: {stop_reason}")

                    # ⭐ 중단 시 step_context_data를 workflow/state에 저장 (Intent Recovery용)
                    save_session_data(
                        session_id,
                        "workflow",
                        "state",
                        {
                            "status": stop_reason,
                            "request": current_query,
                            "plan": plan,
                            "step_context_data": step_context_data,  # ⭐ 이전 단계 결과 저장
                            "stopped_at_step": i,
                            "stopped_agent": agent_name,
                        },
                    )

                    final_response = {
                        "session_id": session_id,
                        "status": stop_reason,
                        "last_agent": agent_name,
                        "message": stop_message,
                        "partial_results": results,
                    }
                    save_session_data(session_id, "workflow", "result", final_response)
                    return final_response

                # === 성공 처리 ===
                # 사용자 친화적 메시지 생성
                user_message = self._format_step_result(agent_name, step_result)

                results.append(
                    {
                        "step_index": i,
                        "agent": agent_name,
                        "status": "success",
                        "output": step_result,
                        "user_message": user_message,  # ⭐ 포맷팅된 메시지
                    }
                )

                # 컨텍스트 업데이트
                if isinstance(step_result, dict):
                    step_context_data.update(step_result)

                    # ⭐ NEW: mail_agent 결과에서 user_email 명시적 추출
                    # fetch_result가 중첩되어 있으면 평면화하여 저장
                    if agent_name == "mail_agent":
                        fetch_result = step_result.get("fetch_result", {})
                        if fetch_result.get("user_email"):
                            step_context_data["user_email"] = fetch_result["user_email"]
                            logger.info(
                                f"📧 Extracted user_email from fetch_result: {fetch_result['user_email']}"
                            )

                save_session_data(session_id, agent_name, "last_result", step_result)

            except Exception as e:
                logger.error(f"❌ Error at Step {i}: {e}")
                return {
                    "session_id": session_id,
                    "status": "error",
                    "message": f"System Error: {str(e)}",
                    "partial_results": results,
                }

        # =================================================================
        # 5. Completion
        # =================================================================

        final_response = {
            "session_id": session_id,
            "status": "completed",
            "plan": plan,
            "results": results,
        }

        save_session_data(session_id, "workflow", "result", final_response)
        logger.info("🎉 Workflow Completed Successfully")

        return final_response

    # =================================================================
    # Streaming Handler - 각 Step 완료 시 즉시 yield
    # =================================================================
    async def handle_streaming(self, session_id: str, user_request: str):
        """
        스트리밍 실행 핸들러: 각 step 완료 시 즉시 yield

        Yields:
            dict: 다음 형식의 이벤트 딕셔너리
                - type: "planning", "step_start", "step_complete", "step_error", "workflow_complete"
                - agent: agent 이름 (step 관련 이벤트인 경우)
                - user_message: 포맷팅된 사용자 메시지
                - output: 원본 결과 데이터
        """
        check_kill_switch()
        logger.info(f"🏁 [STREAMING] Engine Started: {user_request}")

        # ===== 0. Redis Status Check & User Notification =====
        from shared.redis_config import (
            get_redis_client,
            USE_MEMORY_FALLBACK,
            InMemoryFallbackClient,
        )

        redis_client = get_redis_client()
        if isinstance(redis_client, InMemoryFallbackClient):
            yield {
                "type": "system_notice",
                "level": "warning",
                "message": "⚠️ Redis가 연결되지 않아 메모리 캐시를 사용 중입니다. 세션 데이터가 서버 재시작 시 초기화됩니다.",
            }

        # ===== 0.5. Confirmation Response Detection (확인 응답 감지) =====
        last_workflow_result = get_session_data(session_id, "workflow", "result")
        pending_action = get_session_data(session_id, "workflow", "pending_action")

        # 이전 턴이 need_info 또는 need_confirmation 상태이고, pending_action이 있다면
        if (
            last_workflow_result
            and last_workflow_result.get("status") in ["need_info", "need_confirmation"]
            and pending_action
        ):
            previous_question = pending_action.get("message", "")

            # 1차: 패턴 매칭 (빠름)
            if is_confirmation_response(user_request):
                logger.info(
                    f"✅ [STREAMING][Pattern] Confirmation detected! Resuming pending action..."
                )

                # ⭐ NEW: next_action이 있으면 Planner 우회하고 바로 해당 액션 실행
                next_action = pending_action.get("next_action")
                if next_action:
                    logger.info(
                        f"🚀 [STREAMING] Direct execution of next_action: {next_action}"
                    )
                    agent_name = pending_action.get("agent", "mail_agent")
                    step_context = pending_action.get("step_context_data", {})
                    saved_context = (
                        get_session_data(session_id, "workflow", "global_context") or {}
                    )

                    agent = self.remote_agents.get(agent_name)
                    if agent:
                        yield {
                            "type": "step_start",
                            "step_index": 0,
                            "agent": agent_name,
                            "message": f"🚀 {next_action} 실행 중...",
                        }

                        payload = {
                            "session_id": session_id,
                            "task_description": f"{next_action} 실행",
                            "action": next_action,
                            **step_context,
                            **saved_context,
                        }
                        save_session_data(
                            session_id, "workflow", "pending_action", None
                        )

                        step_result = await self._run_remote_with_retry(
                            agent, payload, 2
                        )
                        user_message = self._format_step_result(agent_name, step_result)

                        yield {
                            "type": "step_complete",
                            "step_index": 0,
                            "agent": agent_name,
                            "status": step_result.get("status", "success"),
                            "output": step_result,
                            "user_message": user_message,
                        }

                        # ⭐ FALLBACK: analyze 완료 후 high_risk 있으면 report 확인
                        if next_action == "analyze" and agent_name == "mail_agent":
                            import re

                            data = step_result.get("data", {})
                            high_risk_count = data.get("high_risk_count", 0)

                            # 메시지에서 고위험 개수 파싱 fallback
                            if high_risk_count == 0:
                                message = step_result.get("message", "")
                                match = re.search(
                                    r"고위험.*?(\d+)개|(\d+)개.*?고위험|(\d+)\s*high",
                                    message,
                                    re.IGNORECASE,
                                )
                                if match:
                                    high_risk_count = int(
                                        match.group(1)
                                        or match.group(2)
                                        or match.group(3)
                                    )

                            if high_risk_count > 0:
                                logger.info(
                                    f"🚨 [STREAMING][CONFIRMATION] Analyze found {high_risk_count} HIGH risk emails, asking for report confirmation"
                                )

                                # pending_action 저장
                                save_session_data(
                                    session_id,
                                    "workflow",
                                    "pending_action",
                                    {
                                        "original_request": user_request,
                                        "pending_query": "스팸 신고 진행",
                                        "next_action": "report",
                                        "message": f"고위험 스팸 메일 {high_risk_count}개를 신고할까요?",
                                        "waiting_for": "confirmation",
                                        "step_context_data": step_context,
                                        "current_step": 0,
                                        "agent": agent_name,
                                    },
                                )

                                yield {
                                    "type": "need_confirmation",
                                    "message": f"고위험 스팸 메일 {high_risk_count}개를 신고할까요?",
                                }
                                return

                        yield {
                            "type": "workflow_complete",
                            "status": "completed",
                            "results": [{"agent": agent_name, "output": step_result}],
                        }
                        return

                user_request = pending_action.get("pending_query", user_request)
                save_session_data(session_id, "workflow", "pending_action", None)
            elif is_negation_response(user_request):
                logger.info(
                    "❌ [STREAMING][Pattern] Negation detected! Cancelling pending action."
                )
                save_session_data(session_id, "workflow", "pending_action", None)
                yield {
                    "type": "workflow_complete",
                    "status": "cancelled",
                    "message": "작업이 취소되었습니다.",
                }
                return
            # 2차: 짧은 응답인데 패턴 매칭 실패 → LLM 분류 (폴백)
            elif len(user_request.strip()) < 50:
                logger.info(
                    f"🧠 [STREAMING][LLM Fallback] Classifying ambiguous response: '{user_request}'"
                )
                intent = await self._classify_intent_via_llm(
                    user_request, previous_question
                )

                if intent == "confirm":
                    logger.info(
                        f"✅ [STREAMING][LLM] Confirmation detected! Resuming pending action..."
                    )
                    user_request = pending_action.get("pending_query", user_request)
                    save_session_data(session_id, "workflow", "pending_action", None)
                elif intent == "cancel":
                    logger.info(
                        "❌ [STREAMING][LLM] Negation detected! Cancelling pending action."
                    )
                    save_session_data(session_id, "workflow", "pending_action", None)
                    yield {
                        "type": "workflow_complete",
                        "status": "cancelled",
                        "message": "작업이 취소되었습니다.",
                    }
                    return
                # "new_request" 또는 "provide_info"는 기존 로직으로 진행

        # ===== 1. Context Management =====
        # 1-0. Check if previous turn was need_info -> extract expected_keys hint
        expected_keys = None
        if last_workflow_result and last_workflow_result.get("status") in [
            "need_info",
            "stopped",
            "error",
            "fail",
        ]:
            # Parse expected keys from the message
            message = last_workflow_result.get("message", "")
            if "admin_email" in message.lower():
                expected_keys = expected_keys or []
                expected_keys.append("admin_email")
            if "domain" in message.lower():
                expected_keys = expected_keys or []
                expected_keys.append("domain")
            if expected_keys:
                logger.info(
                    f"🔑 [STREAMING] Detected need_info hint: expected_keys={expected_keys}"
                )

        # 1-1. LLM을 통해 현재 발화에서 파라미터 추출 (with hint)
        new_context = await self._extract_context_via_llm(user_request, expected_keys)
        saved_context = get_session_data(session_id, "workflow", "global_context") or {}

        # ⭐ NEW: pending_action에 저장된 컨텍스트 복원
        pending_context = {}
        if pending_action and pending_action.get("waiting_for") == "info":
            pending_context = pending_action.get("context", {})
            if pending_context:
                logger.info(
                    f"🔄 [STREAMING] Restoring context from pending_action: {list(pending_context.keys())}"
                )

        # 병합 (기존 값 + pending_action 컨텍스트 + 새로운 값)
        final_context = {**saved_context, **pending_context, **new_context}

        if new_context or pending_context:
            save_session_data(session_id, "workflow", "global_context", final_context)

        # ===== 2. Intent Recovery =====
        last_workflow_result = get_session_data(session_id, "workflow", "result")
        current_query = user_request
        recovered_step_context = {}  # ⭐ 복원된 step_context_data

        # 🔍 DEBUG: Log Intent Recovery check
        logger.info(f"🔍 [Intent Recovery] session_id: {session_id}")
        logger.info(
            f"🔍 [Intent Recovery] last_workflow_result: {last_workflow_result}"
        )
        logger.info(f"🔍 [Intent Recovery] new_context: {new_context}")

        if (
            last_workflow_result
            and last_workflow_result.get("status")
            in ["need_info", "stopped", "error", "fail"]
            and new_context
        ):
            # ⭐ FIX: Prioritize pending_action.original_request over workflow/state
            # When ask_user mode, the current request is saved in pending_action, not workflow/state
            if pending_action and pending_action.get("original_request"):
                original_request = pending_action.get("original_request")
                logger.info(
                    f"[Intent Recovery] Using pending_action.original_request: {original_request}"
                )
                workflow_state = {}  # pending_action 사용 시 workflow_state 무시
            else:
                workflow_state = get_session_data(session_id, "workflow", "state") or {}
                original_request = workflow_state.get("request", "")
                logger.info(
                    f"[Intent Recovery] Using workflow_state.request: {original_request}"
                )
            # ⭐ 이전 워크플로우에서 쌓인 step_context_data 복원
            recovered_step_context = workflow_state.get("step_context_data", {})
            if recovered_step_context:
                logger.info(
                    f"🔄 [STREAMING] Recovered step_context_data: {list(recovered_step_context.keys())}"
                )

            logger.info(f"[Intent Recovery] workflow_state: {workflow_state}")
            logger.info(f"[Intent Recovery] original_request: {original_request}")

            if original_request:
                current_query = f"{original_request}. (Updated Info: {json.dumps(new_context, ensure_ascii=False)})"
                logger.info(f"[Intent Recovery] Merged query: {current_query[:100]}...")
            else:
                logger.warning("[Intent Recovery] original_request is empty!")
        else:
            logger.info("[Intent Recovery] Conditions not met, using original query")

        # ===== 3. Planning (with Cache Context) =====
        yield {
            "type": "planning",
            "message": "워크플로우를 계획 중입니다...",
        }

        # 캐시된 에이전트 확인
        cached_agents = get_cached_agents(session_id)
        if cached_agents:
            logger.info(
                f"📦 [STREAMING][CACHE] Found cached data from: {cached_agents}"
            )

        # ⭐ 글로벌 credentials 검사 제거됨
        # 각 에이전트별 필수 인자는 Step 레벨에서 _check_required_arguments()로 검증
        # - user_agent, drive_agent: admin_email, domain
        # - mail_agent: user_email, date_option

        plan = await run_planner(
            self.model, current_query, cached_agents, session_context=final_context
        )

        if plan.get("execution_mode") == "ask_user":
            # ⭐ Pending Action 저장: context도 함께 저장하여 추가 정보 제공 시 복원 가능
            save_session_data(
                session_id,
                "workflow",
                "pending_action",
                {
                    "original_request": user_request,
                    "pending_query": current_query,
                    "message": plan.get("message"),
                    "waiting_for": "info",  # confirmation이 아닌 info 대기
                    "context": final_context,  # ⭐ NEW: 컨텍스트 저장
                    "intent": plan.get("intent", ""),  # ⭐ NEW: 의도 저장
                },
            )
            logger.info(
                f"💾 [STREAMING] Saved pending_action with context: {list(final_context.keys())}"
            )
            # need_info 결과도 저장 (다음 턴에서 상태 확인용)
            save_session_data(
                session_id,
                "workflow",
                "result",
                {
                    "status": "need_info",
                    "message": plan.get("message", "구체적인 작업을 말씀해 주세요."),
                },
            )
            yield {
                "type": "need_info",
                "message": plan.get("message", "구체적인 작업을 말씀해 주세요."),
            }
            return

        # Plan 정보 yield
        steps = plan.get("steps", [])
        yield {
            "type": "plan_ready",
            "message": f"계획 완료: {len(steps)}단계 작업을 시작합니다.",
            "steps": [s.get("agent") for s in steps],
        }

        save_session_data(
            session_id,
            "workflow",
            "state",
            {"status": "running", "request": current_query, "plan": plan},
        )

        results = []
        # ⭐ Intent Recovery 시 이전 step_context_data 복원
        step_context_data = (
            recovered_step_context.copy() if recovered_step_context else {}
        )

        # ⭐ 캐시된 에이전트 데이터를 step_context_data에 미리 로드
        # Planner가 user_agent 단계를 건너뛸 경우에도 유저 데이터가 전달되도록
        if cached_agents and "user" in cached_agents or "user_agent" in cached_agents:
            if "user_emails" not in step_context_data:
                user_cache = get_user_list_from_session(session_id)
                if user_cache.get("status") == "success":
                    step_context_data["user_emails"] = user_cache.get("user_emails", [])
                    step_context_data["cached_admin_email"] = user_cache.get(
                        "admin_email"
                    )
                    step_context_data["cached_domain"] = user_cache.get("domain")
                    logger.info(
                        f"📦 [STREAMING] Pre-loaded cached user data: {len(step_context_data.get('user_emails', []))} users"
                    )

        # ===== 4. Execution Loop =====
        for i, step in enumerate(steps):
            agent_name = step.get("agent")
            agent = self.remote_agents.get(agent_name)

            if not agent:
                yield {
                    "type": "error",
                    "message": f"❌ Unknown agent: {agent_name}",
                }
                return

            # Step 시작 알림
            yield {
                "type": "step_start",
                "step_index": i,
                "agent": agent_name,
                "message": f"🚀 [{i+1}/{len(steps)}] {agent_name} 실행 중...",
            }

            # ⭐ NEW: 필수 인자 검증 (Step 레벨)
            # step_context_data도 포함하여 이전 단계 결과 확인 가능하게
            step_input = step.get("input", {})
            merged_context = {**final_context, **step_context_data}
            missing_fields = self._check_required_arguments(
                agent_name, merged_context, step_input
            )

            if missing_fields:
                missing_msg = (
                    f"⚠️ {agent_name} 실행을 위해 다음 정보가 필요합니다:\n"
                    + "\n".join(f"  • {f}" for f in missing_fields)
                )
                logger.info(
                    f"🔐 [STREAMING][VALIDATION] Missing required arguments: {missing_fields}"
                )

                # Pending Action 저장하여 정보 수집 후 재개
                save_session_data(
                    session_id,
                    "workflow",
                    "pending_action",
                    {
                        "original_request": user_request,
                        "pending_query": current_query,
                        "message": missing_msg,
                        "waiting_for": "info",
                        "context": final_context,
                        "current_step": i,
                    },
                )

                # 결과 저장 (다음 턴에서 Intent Recovery용)
                save_session_data(
                    session_id,
                    "workflow",
                    "result",
                    {"status": "need_info", "message": missing_msg},
                )

                yield {
                    "type": "need_info",
                    "step_index": i,
                    "agent": agent_name,
                    "message": missing_msg,
                }
                return

            payload = {
                "session_id": session_id,
                "task_description": step.get(
                    "description", f"Execute {agent_name} task"
                ),  # ⭐ Task description for agent
                **step_context_data,
                **step_input,
                **final_context,
            }

            try:
                step_result = await self._run_remote_with_retry(agent, payload, 2)

                # 단락 평가
                should_stop = False
                stop_reason = ""
                stop_message = ""

                if isinstance(step_result, dict):
                    status = step_result.get("status", "unknown")
                    error_code = step_result.get("code", "")

                    # 명시적 중단 신호 - error 상태는 코드별로 세분화
                    if status == "error":
                        should_stop = True
                        stop_reason = error_code or "error"
                        stop_message = step_result.get(
                            "message", "오류가 발생했습니다."
                        )
                        logger.error(
                            f"❌ [STREAMING] Step {i} error: [{error_code}] {stop_message}"
                        )
                    elif status in ["need_info", "fail", "ask_user", "no_data"]:
                        should_stop = True
                        stop_reason = status
                        stop_message = step_result.get(
                            "message", "작업을 계속할 수 없습니다."
                        )

                    # ⭐ NEW: next_action 필드 처리 (스트리밍 버전)
                    next_action = step_result.get("next_action")

                    logger.info(f"Step {i} result: {step_result}")
                    logger.info(f"Next action: {next_action}")

                    if next_action and isinstance(next_action, dict):
                        action = next_action.get("action")
                        requires_confirmation = next_action.get(
                            "requires_confirmation", False
                        )
                        confirmation_message = next_action.get(
                            "confirmation_message", ""
                        )

                        # ⭐ NEW: mail_agent fetch 결과 0건이면 confirmation 건너뜀
                        if agent_name == "mail_agent" and action == "analyze":
                            # email_count 또는 emails 배열 길이로 확인
                            data = step_result.get("data", {})
                            email_count = (
                                data.get("email_count")
                                or len(data.get("emails", []))
                                or len(data.get("email_ids", []))
                            )
                            if email_count == 0:
                                logger.info(
                                    f"📭 [STREAMING][SKIP CONFIRMATION] No emails to analyze, skipping confirmation"
                                )
                                requires_confirmation = False

                        if action and requires_confirmation:

                            logger.info(
                                f"📌 [STREAMING] Next action detected: {action}"
                            )

                            # pending_action 저장
                            save_session_data(
                                session_id,
                                "workflow",
                                "pending_action",
                                {
                                    "original_request": current_query,
                                    "pending_query": f"{action} 진행",
                                    "next_action": action,
                                    "message": confirmation_message
                                    or step_result.get("message", ""),
                                    "waiting_for": "confirmation",
                                    "step_context_data": step_context_data,
                                    "current_step": i,
                                    "agent": agent_name,
                                },
                            )
                            logger.info(
                                f"💾 [STREAMING] Saved pending_action for next_action: {action}"
                            )

                            should_stop = True
                            stop_reason = "need_confirmation"
                            stop_message = (
                                step_result.get("message", "")
                                + "\n\n"
                                + confirmation_message
                            )

                    # ⭐ FALLBACK: mail_agent fetch 성공 후 next_action이 없어도 확인 메시지 표시
                    if agent_name == "mail_agent" and not should_stop:
                        # 여러 가능한 위치에서 email_ids 추출 시도
                        email_ids = (
                            step_result.get("email_ids")
                            or step_result.get("fetch_result", {}).get("email_ids")
                            or step_result.get("data", {}).get("email_ids")
                            or []
                        )
                        # email_count도 fallback으로 확인
                        email_count = (
                            step_result.get("email_count")
                            or step_result.get("data", {}).get("email_count")
                            or len(email_ids)
                        )

                        # ⭐ 추가 fallback: 메시지 텍스트에서 "N건" 패턴 파싱
                        if email_count == 0:
                            import re

                            message = step_result.get("message", "")
                            # "5건", "메일 5건", "5 emails" 등의 패턴 매칭
                            count_match = re.search(r"(\d+)\s*건", message)
                            if not count_match:
                                count_match = re.search(
                                    r"(\d+)\s*emails?", message, re.IGNORECASE
                                )
                            if count_match:
                                email_count = int(count_match.group(1))
                                logger.info(
                                    f"📧 [STREAMING][FALLBACK] Parsed email count from message: {email_count}"
                                )

                        # fetch 결과가 있고, next_action이 처리되지 않았으면 fallback
                        if email_count > 0 and not step_result.get("next_action"):
                            logger.info(
                                f"📧 [STREAMING][FALLBACK] mail_agent returned {email_count} emails without next_action, adding confirmation"
                            )

                            # pending_action 저장
                            save_session_data(
                                session_id,
                                "workflow",
                                "pending_action",
                                {
                                    "original_request": current_query,
                                    "pending_query": "스팸 분석 진행",
                                    "next_action": "analyze",
                                    "message": "스팸 분석을 진행할까요?",
                                    "waiting_for": "confirmation",
                                    "step_context_data": step_context_data,
                                    "current_step": i,
                                    "agent": agent_name,
                                },
                            )

                            should_stop = True
                            stop_reason = "need_confirmation"
                            stop_message = (
                                step_result.get("message", "")
                                + "\n\n스팸 분석을 진행할까요?"
                            )

                    # ⭐ FALLBACK: mail_agent analyze 완료 후 high_risk 있으면 report 확인
                    step_input = step.get("input", {})
                    step_mode = step_input.get("mode", "")
                    step_action = step_input.get("action", "")

                    if agent_name == "mail_agent" and not should_stop:
                        if step_mode == "analyze" or step_action == "analyze":
                            # 분석 결과에서 high_risk_count 확인
                            data = step_result.get("data", {})
                            high_risk_count = data.get("high_risk_count", 0)

                            # 메시지에서 고위험 개수 파싱 fallback
                            if high_risk_count == 0:
                                import re

                                message = step_result.get("message", "")
                                match = re.search(
                                    r"고위험.*?(\d+)개|(\d+)개.*?고위험|(\d+)\s*high",
                                    message,
                                    re.IGNORECASE,
                                )
                                if match:
                                    high_risk_count = int(
                                        match.group(1)
                                        or match.group(2)
                                        or match.group(3)
                                    )

                            if high_risk_count > 0 and not step_result.get(
                                "next_action"
                            ):
                                logger.info(
                                    f"🚨 [STREAMING][FALLBACK] mail_agent analyze found {high_risk_count} HIGH risk emails, adding report confirmation"
                                )

                                # pending_action 저장
                                save_session_data(
                                    session_id,
                                    "workflow",
                                    "pending_action",
                                    {
                                        "original_request": current_query,
                                        "pending_query": "스팸 신고 진행",
                                        "next_action": "report",
                                        "message": f"고위험 스팸 메일 {high_risk_count}개를 신고할까요?",
                                        "waiting_for": "confirmation",
                                        "step_context_data": step_context_data,
                                        "current_step": i,
                                        "agent": agent_name,
                                    },
                                )

                                should_stop = True
                                stop_reason = "need_confirmation"
                                stop_message = (
                                    step_result.get("message", "")
                                    + f"\n\n고위험 스팸 메일 {high_risk_count}개를 신고할까요?"
                                )

                    if (
                        not should_stop
                        and agent_name == "user_agent"
                        and i < len(steps) - 1
                    ):

                        users = step_result.get("users", [])
                        if isinstance(users, list) and len(users) == 0:
                            should_stop = True
                            stop_reason = "no_data"
                            stop_message = (
                                "조건에 맞는 사용자를 찾을 수 없어 작업을 중단합니다."
                            )

                if should_stop:
                    yield {
                        "type": "step_stopped",
                        "step_index": i,
                        "agent": agent_name,
                        "status": stop_reason,
                        "code": (
                            error_code if error_code else stop_reason
                        ),  # 에러 코드 추가
                        "message": stop_message,
                    }
                    # ⭐ FIX: Save BOTH result AND state for Intent Recovery
                    save_session_data(
                        session_id,
                        "workflow",
                        "result",
                        {
                            "session_id": session_id,
                            "status": stop_reason,
                            "last_agent": agent_name,
                            "message": stop_message,
                            "partial_results": results,
                        },
                    )
                    # ⭐ CRITICAL: Save state with original request for Intent Recovery
                    save_session_data(
                        session_id,
                        "workflow",
                        "state",
                        {
                            "status": stop_reason,
                            "request": current_query,  # Original request
                            "plan": plan,  # Original plan
                            "step_context_data": step_context_data,  # ⭐ 이전 단계 결과 저장
                            "stopped_at_step": i,
                            "stopped_agent": agent_name,
                        },
                    )
                    logger.info(
                        f"💾 Saved workflow state for Intent Recovery: {current_query[:50]}..."
                    )
                    return

                # ⭐ Step 완료 - 즉시 yield
                user_message = self._format_step_result(agent_name, step_result)

                step_data = {
                    "step_index": i,
                    "agent": agent_name,
                    "status": "success",
                    "output": step_result,
                    "user_message": user_message,
                }
                results.append(step_data)

                yield {
                    "type": "step_complete",
                    **step_data,
                }

                if isinstance(step_result, dict):
                    step_context_data.update(step_result)

                    # ⭐ NEW: mail_agent 결과에서 user_email 명시적 추출
                    if agent_name == "mail_agent":
                        fetch_result = step_result.get("fetch_result", {})
                        if fetch_result.get("user_email"):
                            step_context_data["user_email"] = fetch_result["user_email"]
                            logger.info(
                                f"📧 [STREAMING] Extracted user_email: {fetch_result['user_email']}"
                            )

                save_session_data(session_id, agent_name, "last_result", step_result)

            except Exception as e:
                logger.error(f"❌ Error at Step {i}: {e}")
                yield {
                    "type": "step_error",
                    "step_index": i,
                    "agent": agent_name,
                    "message": f"System Error: {str(e)}",
                }
                return

        # ===== 5. Completion =====
        final_response = {
            "session_id": session_id,
            "status": "completed",
            "plan": plan,
            "results": results,
        }
        save_session_data(session_id, "workflow", "result", final_response)

        yield {
            "type": "workflow_complete",
            "message": "모든 작업이 완료되었습니다.",
            "results": results,
        }
