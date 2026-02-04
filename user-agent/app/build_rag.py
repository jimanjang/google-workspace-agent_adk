import vertexai
from vertexai.preview import rag
import os
import subprocess
import dotenv

dotenv.load_dotenv()

PROJECT_ID = os.getenv("GOOGLE_CLOUD_PROJECT")
LOCATION = "asia-northeast3"
GCS_BUCKET = "agent-build-challenge-rag-corpus"
KNOWLEDGE_BASE_PATH = f"gs://{GCS_BUCKET}/knowledge_base.md"

# Secret Manager 시크릿 이름
SECRET_NAME = "rag-corpus-name"

# 초기화
vertexai.init(project=PROJECT_ID, location=LOCATION)


def update_secret_manager(corpus_name: str) -> bool:
    """Secret Manager의 시크릿 버전을 업데이트합니다."""
    try:
        # 시크릿 존재 여부 확인
        check_cmd = f"gcloud secrets describe {SECRET_NAME} --project={PROJECT_ID}"
        result = subprocess.run(check_cmd, shell=True, capture_output=True, text=True)

        if result.returncode != 0:
            # 시크릿이 없으면 새로 생성
            print(f"🔐 Creating new secret: {SECRET_NAME}")
            create_cmd = f"gcloud secrets create {SECRET_NAME} --replication-policy=automatic --project={PROJECT_ID}"
            subprocess.run(create_cmd, shell=True, check=True)

        # 새 버전 추가
        print(f"🔄 Adding new version to secret: {SECRET_NAME}")
        add_version_cmd = f"printf '%s' '{corpus_name}' | gcloud secrets versions add {SECRET_NAME} --data-file=- --project={PROJECT_ID}"
        subprocess.run(add_version_cmd, shell=True, check=True)

        print(f"✅ Secret Manager updated: {SECRET_NAME}")
        return True

    except subprocess.CalledProcessError as e:
        print(f"❌ Failed to update Secret Manager: {e}")
        return False


def build_vertex_rag_corpus(file_path_in_gcs: str):
    """기존 build_vector_db() 기능을 대체"""

    # 1. 코퍼스 생성 (ChromaDB의 Collection 생성과 매칭)
    # 임베딩 모델을 직접 로드하지 않고 설정만 전달합니다.
    embedding_model_config = rag.EmbeddingModelConfig(
        publisher_model=f"projects/{PROJECT_ID}/locations/{LOCATION}/publishers/google/models/text-embedding-004"
    )

    corpus = rag.create_corpus(
        display_name="workspace_query_guide",
        embedding_model_config=embedding_model_config,
    )

    # 2. 문서 업로드 및 인덱싱 (Loader + Splitter + Chroma.from_documents 대체)
    # chunk_size, overlap 설정을 여기서 직접 합니다.
    rag.import_files(
        corpus.name,
        paths=[file_path_in_gcs],
        chunk_size=500,
        chunk_overlap=50,
    )

    print(f"✅ 코퍼스 생성 완료: {corpus.name}")
    return corpus.name


if __name__ == "__main__":
    print(f"📂 GCS 파일 경로: {KNOWLEDGE_BASE_PATH}")
    print(f"🔧 프로젝트 ID: {PROJECT_ID}")
    print(f"🌍 리전: {LOCATION}")
    print("=" * 50)

    corpus_name = build_vertex_rag_corpus(KNOWLEDGE_BASE_PATH)

    print("\n" + "=" * 50)
    print("🔐 Updating Secret Manager...")
    if update_secret_manager(corpus_name):
        print(f"✅ Secret '{SECRET_NAME}' has been updated automatically!")
    else:
        print(f"\n⚠️  Please update the secret manually:")
        print(
            f"   gcloud secrets versions add {SECRET_NAME} --data-file=- <<< '{corpus_name}'"
        )

    print("\n" + "=" * 50)
    print(f"🎯 RAG_CORPUS_NAME={corpus_name}")
