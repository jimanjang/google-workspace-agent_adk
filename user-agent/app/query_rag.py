import os
import dotenv
import vertexai
from vertexai.preview import rag
from google import genai
from google.genai.types import GenerateContentConfig

dotenv.load_dotenv()

import logging

logging.basicConfig(level=logging.INFO)

PROJECT_ID = os.getenv("GOOGLE_CLOUD_PROJECT")
RAG_LOCATION = "asia-northeast3"  # RAG 코퍼스 리전
LLM_LOCATION = "us-central1"  # Gemini 모델 리전 (LLM은 별도)
RAG_CORPUS_NAME = os.getenv("RAG_CORPUS_NAME")

# Vertex AI 초기화 (RAG용)
vertexai.init(project=PROJECT_ID, location=RAG_LOCATION)

# Genai 클라이언트 초기화 (LLM용)
client = genai.Client(
    vertexai=True,
    project=PROJECT_ID,
    location=LLM_LOCATION,
)

SYSTEM_INSTRUCTION = """당신은 Google Admin SDK Query 생성기입니다.
참고 문서를 바탕으로 사용자 요청을 API 쿼리로 변환하세요.
isArchived와 isSuspended의 차이를 반드시 준수하세요.
- 아카이브/보관: isArchived=true
- 정지/잠김: isSuspended=true
결과는 오직 쿼리 문자열만 반환하고, 불가능하면 빈 문자열을 반환합니다."""


def generate_admin_query(user_query: str) -> str:
    """
    기존 agent.py와의 호환성을 위한 wrapper 함수.
    환경변수에서 RAG_CORPUS_NAME을 로드하여 사용합니다.
    """
    if not RAG_CORPUS_NAME:
        raise ValueError(
            "RAG_CORPUS_NAME 환경변수가 설정되지 않았습니다. build_rag.py를 먼저 실행하세요."
        )

    return generate_admin_query_with_rag_engine(user_query, RAG_CORPUS_NAME)


def generate_admin_query_with_rag_engine(user_query: str, corpus_name: str) -> str:
    """
    RAG Engine을 사용하여 Admin SDK 쿼리를 생성합니다.

    1단계: RAG 코퍼스에서 관련 컨텍스트 검색
    2단계: 검색된 컨텍스트를 포함하여 LLM에 쿼리 생성 요청
    """

    logging.info(f"User query: {user_query}")

    # 1단계: RAG 검색 (asia-northeast3에서 실행)
    response = rag.retrieval_query(
        rag_resources=[
            rag.RagResource(
                rag_corpus=corpus_name,
            )
        ],
        text=user_query,
        similarity_top_k=3,
        vector_distance_threshold=0.5,
    )

    # 검색된 컨텍스트 추출
    contexts = []
    if response.contexts and response.contexts.contexts:
        for ctx in response.contexts.contexts:
            contexts.append(ctx.text)

    context_text = (
        "\n\n---\n\n".join(contexts) if contexts else "관련 문서를 찾을 수 없습니다."
    )

    # 2단계: LLM 호출 (us-central1에서 실행)
    prompt = f"""[참고 문서]
{context_text}

[사용자 요청]
{user_query}

[지시사항]
위 참고 문서를 바탕으로 사용자 요청에 맞는 Google Admin SDK 쿼리를 생성하세요.
결과는 쿼리 문자열만 반환하세요. 불가능하면 빈 문자열을 반환하세요."""

    llm_response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt,
        config=GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            temperature=0.1,
        ),
    )

    final_query = llm_response.text.strip().replace("```", "").strip()
    logging.info(f"Final query: {final_query}")
    return final_query
