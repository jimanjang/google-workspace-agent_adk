# shared/api_client.py
"""
Shared Google API client builder with timeout support.

Google API 클라이언트 생성 시 일관된 타임아웃 설정을 적용합니다.
"""

import os
import logging
from typing import Optional
from googleapiclient.discovery import build
import httplib2

logger = logging.getLogger(__name__)

# 기본 타임아웃 설정 (초)
DEFAULT_TIMEOUT = int(os.getenv("API_TIMEOUT", "60"))


def build_api_client(
    service_name: str,
    version: str,
    credentials,
    timeout: int = None,
    cache_discovery: bool = False,
) -> object:
    """
    타임아웃이 설정된 Google API 클라이언트를 생성합니다.

    Args:
        service_name: API 서비스 이름 (예: 'gmail', 'drive', 'admin')
        version: API 버전 (예: 'v1', 'v3', 'directory_v1')
        credentials: 인증 정보
        timeout: 타임아웃 (초), None이면 DEFAULT_TIMEOUT 사용
        cache_discovery: Discovery 문서 캐싱 여부

    Returns:
        Google API 클라이언트 서비스 객체
    """
    timeout_seconds = timeout or DEFAULT_TIMEOUT

    # httplib2에 타임아웃 설정
    http = httplib2.Http(timeout=timeout_seconds)

    # 인증된 HTTP 객체 생성
    authorized_http = credentials.authorize(http)

    logger.debug(
        f"Building {service_name} ({version}) client with timeout={timeout_seconds}s"
    )

    return build(
        service_name,
        version,
        http=authorized_http,
        cache_discovery=cache_discovery,
    )


# 편의 함수들
def build_gmail_client(credentials, timeout: int = None):
    """Gmail API 클라이언트 생성"""
    return build_api_client("gmail", "v1", credentials, timeout)


def build_drive_client(credentials, timeout: int = None):
    """Drive API 클라이언트 생성"""
    return build_api_client("drive", "v3", credentials, timeout)


def build_admin_client(credentials, timeout: int = None):
    """Admin SDK 클라이언트 생성"""
    return build_api_client("admin", "directory_v1", credentials, timeout)
