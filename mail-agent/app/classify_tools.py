import re
import unicodedata
from urllib.parse import urlparse
from email import message_from_string
from email.utils import parseaddr
import os

from .fetch_tools import fetch_email_detail
from .helper import decode_mime_header

import time
import logging

logger = logging.getLogger("classify_tools")
logger.setLevel(logging.INFO)


def get_email_body(msg):
    """Extract only the body text from an email message."""
    body = ""
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            cdispo = str(part.get("Content-Disposition"))
            # skip any attachments
            if ctype == "text/plain" and "attachment" not in cdispo:
                try:
                    body += part.get_payload(decode=True).decode(
                        "utf-8", errors="ignore"
                    )
                except (UnicodeDecodeError, AttributeError) as e:
                    logger.warning(f"Email body decode failed: {e}")
    else:
        try:
            body = msg.get_payload(decode=True).decode("utf-8", errors="ignore")
        except (UnicodeDecodeError, AttributeError) as e:
            logger.warning(f"Email body decode failed: {e}")
    return body


def _internal_header_analysis(msg) -> dict:
    """
    [Improved] Regex robust against whitespace variations in headers.
    """
    findings = []
    is_spam = False

    auth_results = msg.get("Authentication-Results", "")
    auth_lower = auth_results.lower() if auth_results else ""

    # [Improved] \s* allows flexible spacing (e.g., "spf = fail")
    if re.search(r"spf\s*=\s*(fail|softfail|permerror)", auth_lower):
        findings.append("SPF check failed: sender IP does not match domain policy")
        is_spam = True

    if re.search(r"dkim\s*=\s*(fail|permerror)", auth_lower):
        findings.append("DKIM check failed: email might be spoofed")
        is_spam = True

    if re.search(r"dmarc\s*=\s*(fail|quarantine|reject)", auth_lower):
        findings.append("DMARC policy violation: sender authentication failed")
        is_spam = True

    received_headers = msg.get_all("Received", [])
    received_count = len(received_headers)
    findings.append(f"Received header count (hops): {received_count}")

    if received_count > 12:  # Threshold for excessive hops
        findings.append(f"⚠️ Excessive hop count detected ({received_count})")

    status = (
        "🚨 High spam likelihood (technical failures)"
        if is_spam
        else "✅ No spam signs (technical checks passed)"
    )

    return {
        "tool_name": "header_analysis",
        "is_spam": is_spam,
        "status": status,
        "findings": findings,
        "received_count": received_count,
    }


def _internal_body_analysis(body_text: str) -> dict:
    """
    (Remain the existing logic) Analyzes urgency, sensitive requests, and money keywords.
    """
    findings = []
    spam_score = 0
    THRESHOLD = 2

    if not body_text:
        return {
            "tool_name": "body_analysis",
            "is_spam": False,
            "status": "⚠️ No body content (analysis unavailable)",
            "findings": ["Unable to extract body content."],
        }

    normalized_text = unicodedata.normalize("NFKC", body_text)
    text_lower = normalized_text.lower()

    # 1. Urgency Keywords
    urgency_keywords = [
        "urgent",
        "lock",
        "suspend",
        "immediate",
        "24 hours",
        "warning",
        "expiration",
        "hacked",
        "긴급",
        "즉시",
        "정지",
        "잠금",
        "중단",
        "만료",
        "차단",
        "보안 경고",
    ]
    found_urgency = [k for k in urgency_keywords if k in text_lower]
    if found_urgency:
        score = min(len(found_urgency), 2)
        spam_score += score
        findings.append(
            f"Urgency keywords detected (+{score}): {', '.join(found_urgency)}"
        )

    # 2. CTA / Sensitive Keywords
    cta_keywords = [
        "verify",
        "login",
        "password",
        "click here",
        "credentials",
        "confirm",
        "인증",
        "로그인",
        "비밀번호",
        "계정 확인",
        "여기 클릭",
        "재인증",
        "계정 복구",
    ]
    found_cta = [k for k in cta_keywords if k in text_lower]
    if found_cta:
        score = 2
        spam_score += score
        findings.append(
            f"Sensitive info request detected (+{score}): {', '.join(found_cta)}"
        )

    # 3. Money Keywords
    money_keywords = [
        "bitcoin",
        "btc",
        "winner",
        "lottery",
        "prize",
        "payment",
        "invoice",
        "상금",
        "당첨",
        "환급",
        "송금",
        "비트코인",
        "결제",
        "청구",
    ]
    found_money = [k for k in money_keywords if k in text_lower]
    if found_money:
        score = 2
        spam_score += score
        findings.append(
            f"Money/Reward keywords detected (+{score}): {', '.join(found_money)}"
        )

    # 4. Short body + Link
    if len(text_lower.strip()) < 160 and ("http" in text_lower):
        spam_score += 1
        findings.append("Very short body with link present (+1)")

    is_spam = spam_score >= THRESHOLD
    status = (
        f"🚨 Suspected spam (score: {spam_score}/{THRESHOLD})"
        if is_spam
        else f"✅ Within normal range (score: {spam_score}/{THRESHOLD})"
    )

    return {
        "tool_name": "body_analysis",
        "is_spam": is_spam,
        "status": status,
        "findings": findings,
    }


def _internal_url_analysis(body_text: str, from_header_domain: str) -> dict:
    """
    [Improved] Includes ESP whitelist and better IP regex.
    """
    findings = []
    is_spam = False

    urls = re.findall(r"https?://(?:[-\w.]|(?:%[\da-fA-F]{2}))+(?:[:\d]*)?", body_text)

    if not urls:
        return {
            "tool_name": "url_analysis",
            "is_spam": False,
            "status": "✅ URL safety: no links found",
            "findings": ["No http/https links found."],
        }

    # [New] ESP Whitelist: These services often cause domain mismatch but are legitimate.
    ESP_WHITELIST = [
        "sendgrid.net",
        "amazonaws.com",
        "amazonses.com",
        # "google.com",
        "naver.com",
        "kakao.com",
        "daum.net",
        "hubspot.com",
    ]

    suspicious_tlds = {
        "top",
        "xyz",
        "click",
        "link",
        "loan",
        "win",
        "quest",
        "monster",
        "tk",
        "ml",
        "ga",
        "cf",
    }
    phishing_keywords = [
        "secure",
        "login",
        "verify",
        "bank",
        "crypto",
        "support",
        "billing",
        "보안",
        "로그인",
        "인증",
        "은행",
    ]

    for url in urls:
        try:
            parsed_url = urlparse(url)
            link_domain = parsed_url.netloc.split(":")[
                0
            ].lower()  # Remove port for whitelist check

            # 0. Whitelist check
            if any(wl in link_domain for wl in ESP_WHITELIST):
                continue

            # 1. [Improved] IP-based URL (supports ports e.g., 1.1.1.1:8080)
            if re.match(r"^\d{1,3}(\.\d{1,3}){3}", link_domain):
                findings.append(f"🚨 IP-based URL detected: {url}")
                is_spam = True
                continue

            # 2. Domain Mismatch (with ESP Whitelist applied above)
            if from_header_domain and link_domain:
                # Basic substring check
                if (from_header_domain not in link_domain) and (
                    link_domain not in from_header_domain
                ):
                    findings.append(
                        f"⚠️ Link domain differs from sender: {link_domain} (Sender: {from_header_domain})"
                    )
                    is_spam = True

            # 3. Phishing Keywords in URL
            if any(pk in url.lower() for pk in phishing_keywords):
                findings.append(f"⚠️ Suspicious keyword in URL: {url}")
                is_spam = True

            # 4. Suspicious TLD
            tld = link_domain.rsplit(".", 1)[-1]
            if tld in suspicious_tlds:
                findings.append(f"⚠️ Suspicious TLD ({tld}) detected: {url}")
                is_spam = True

        except Exception:
            pass

    return {
        "tool_name": "url_analysis",
        "is_spam": is_spam,
        "status": "🚨 Warning signs found" if is_spam else "✅ No warning signs",
        "findings": findings,
    }


def _internal_attachment_analysis(msg) -> dict:
    """
    [New] Analyze attachments for malicious file types.
    """
    findings = []
    is_spam = False

    # Executable or Script extensions (High Risk)
    high_risk_exts = {
        ".exe",
        ".scr",
        ".vbs",
        ".js",
        ".bat",
        ".cmd",
        ".com",
        ".cpl",
        ".ps1",
    }
    # Macro-enabled or Archives (Medium Risk)
    medium_risk_exts = {".docm", ".xlsm", ".pptm", ".jar", ".iso", ".img"}

    if msg.is_multipart():
        for part in msg.walk():
            # If Content-Disposition is 'attachment' or filename exists
            cdispo = str(part.get("Content-Disposition", ""))
            filename = part.get_filename()

            if filename:
                filename = decode_mime_header(filename)
                _, ext = os.path.splitext(filename)
                ext = ext.lower()

                if ext in high_risk_exts:
                    findings.append(f"🚨 High-risk attachment detected: {filename}")
                    is_spam = True
                elif ext in medium_risk_exts:
                    findings.append(f"⚠️ Potentially dangerous attachment: {filename}")
                    # Medium risk alone might not trigger SPAM, but adds to findings
                    is_spam = True

    status = (
        "🚨 Malicious attachment detected" if is_spam else "✅ Attachments safe or none"
    )

    return {
        "tool_name": "attachment_analysis",
        "is_spam": is_spam,
        "status": status,
        "findings": findings,
    }


# --- [Main Tool] ---
async def analyze_email_comprehensive(
    raw_email_text: str, email_id: str = "unknown"
) -> dict:
    """
    [Composite Tool] Header + Body + URL + [New] Attachment Analysis
    """
    logger.info(f"[Tool] Analysis Start (ID: {email_id})")

    msg = message_from_string(raw_email_text)
    body_text = get_email_body(msg)

    # Sender Domain Extraction
    _, email_address = parseaddr(msg.get("From", ""))
    from_domain = email_address.split("@")[-1].lower() if "@" in email_address else ""

    # --- Run Sub-Tools ---
    header_result = _internal_header_analysis(msg)
    body_result = _internal_body_analysis(body_text)
    url_result = _internal_url_analysis(body_text, from_domain)
    # [New] Attachment Analysis
    att_result = _internal_attachment_analysis(msg)

    # --- Aggregation ---
    all_findings = (
        header_result["findings"]
        + body_result["findings"]
        + url_result["findings"]
        + att_result["findings"]
    )

    total_spam_signals = 0
    if header_result["is_spam"]:
        total_spam_signals += 1
    if body_result["is_spam"]:
        total_spam_signals += 1
    if url_result["is_spam"]:
        total_spam_signals += 1
    if att_result["is_spam"]:
        total_spam_signals += 1  # Added to score

    # --- Risk Assessment ---
    risk_level = "LOW"
    final_verdict = "Normal"
    header_file_path = None

    # [Logic Update] If a High-Risk Attachment exists, it's immediately HIGH risk
    has_dangerous_file = any(
        "High-risk attachment" in f for f in att_result["findings"]
    )

    if total_spam_signals >= 2 or has_dangerous_file:
        risk_level = "HIGH"
        final_verdict = "🚨 Spam/Phishing"

        # Save Header Logic
        try:
            save_dir = "spam_headers"
            if not os.path.exists(save_dir):
                os.makedirs(save_dir)

            headers_only = (
                raw_email_text.split("\r\n\r\n")[0]
                if "\r\n\r\n" in raw_email_text
                else raw_email_text[:2000]
            )
            safe_id = "".join(c for c in email_id if c.isalnum() or c in "-_")
            filename = f"{save_dir}/{safe_id}_headers.txt"

            with open(filename, "w", encoding="utf-8") as f:
                f.write(headers_only)
            header_file_path = os.path.abspath(filename)
        except Exception as e:
            logger.warning(f"Save header failed: {e}")

    elif total_spam_signals == 1:
        risk_level = "MEDIUM"
        final_verdict = "⚠️ Suspicious"

    logger.info(f"[Tool] Complete: {final_verdict} (Signals: {total_spam_signals})")

    return {
        "summary": f"Analysis result: {final_verdict} (risk: {risk_level})",
        "risk_level": risk_level,
        "details": {
            "header_analysis": header_result,
            "body_analysis": body_result,
            "url_analysis": url_result,
            "attachment_analysis": att_result,  # Added
        },
        "all_findings": all_findings,
        "final_verdict": final_verdict,
        "header_file_path": header_file_path,
    }


from google.adk.tools import ToolContext
from .session_tools import get_search_params, get_fetch_result

from typing import Optional


async def analyze_emails_bulk(
    tool_context: ToolContext, email_ids: list, user_email: Optional[str] = None
) -> dict:
    """
    Fetch multiple emails and perform spam analysis.

    Args:
        email_ids: List of email IDs to analyze
        user_email: Target user's email (optional - falls back to session if not provided)

    Returns: Dict containing 'analysis_results' list.
    """
    # ⭐ Use provided user_email OR read from session
    if not user_email:
        search_params = await get_search_params(tool_context)
        user_email = (
            search_params.get("user_email")
            if search_params.get("status") != "empty"
            else None
        )

        if not user_email:
            # Fallback: try fetch_result
            fetch_result = await get_fetch_result(tool_context)
            user_email = fetch_result.get("user_email")

    if not user_email:
        logger.error("❌ [BULK ANALYZE] user_email not found!")
        return {
            "analysis_results": [],
            "error": "user_email not provided or not found in session",
        }

    logger.info(f"🚀 [BULK ANALYZE] Starting analysis for {len(email_ids)} emails")
    logger.info(f"   👤 User: {user_email}")

    results = []

    if not email_ids:
        logger.warning("⚠️ Input email_ids list is empty.")
        return {"analysis_results": []}

    results = []

    for idx, email_id in enumerate(email_ids):
        try:
            # 1. Fetch logic (기존 유지)
            email_data = fetch_email_detail(user_email, email_id)
            raw_text = email_data.get("raw_email_text", "")

            # Subject 처리 강화
            subject = (
                email_data.get("Subject")
                or email_data.get("subject")
                or "Unknown Subject"
            )

            if not raw_text:
                # ... (에러 처리)
                continue

            # 2. Analyze
            analysis = await analyze_email_comprehensive(raw_text, email_id)

            # 3. Format Result (여기를 수정해야 데이터가 들어갑니다!)
            risk = analysis.get("risk_level", "LOW")
            verdict = analysis.get("final_verdict", "Unknown")

            # [CRITICAL FIX] spam_analyzer 결과에서 'all_findings'를 정확히 매핑
            findings_list = analysis.get("all_findings", [])
            if not findings_list and analysis.get("summary"):
                findings_list = [analysis.get("summary")]

            result_item = {
                "email_id": email_id,
                "subject": subject,  # 확실하게 Subject 전달
                "risk_level": risk,  # 확실하게 Risk Level 전달
                "final_verdict": verdict,  # 확실하게 Verdict 전달
                "all_findings": findings_list,  # Findings 리스트 전달
            }

            results.append(result_item)

            # Logging
            logger.info(f"   Analyzed {email_id[-6:]}: {risk} | {verdict}")

        except Exception as e:
            # ... (에러 핸들링) ...
            results.append(
                {
                    "email_id": email_id,
                    "subject": "Error Analyzing",
                    "risk_level": "UNKNOWN",
                    "final_verdict": "ERROR",
                    "all_findings": [str(e)],
                }
            )

    # ... (마무리 로깅) ...
    logger.info(f"🏁 [BULK ANALYZE] Completed analysis for {len(email_ids)} emails")

    # Pydantic 모델(AnalysisResult)의 필드명인 'analysis_results'로 반환
    return {"analysis_results": results}
