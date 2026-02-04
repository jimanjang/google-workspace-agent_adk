import vertexai
from vertexai.preview import rag
import os
import subprocess
import dotenv
import logging

dotenv.load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("build_rag")

PROJECT_ID = os.getenv("GOOGLE_CLOUD_PROJECT")
LOCATION = "asia-northeast3"  # Standardize on the same region as user-agent
# Using the same bucket, but we might store the file in a different path if needed,
# for now we'll assume the file is at the root or we copy it there.
GCS_BUCKET = "agent-build-challenge-rag-corpus"
KNOWLEDGE_BASE_FILENAME = "planner_knowledge_base.md"
KNOWLEDGE_BASE_URI = f"gs://{GCS_BUCKET}/{KNOWLEDGE_BASE_FILENAME}"

DISPLAY_NAME = "planner_capabilities_corpus"

# Secret Manager 시크릿 이름
SECRET_NAME = "planner-rag-corpus-name"


def update_secret_manager(corpus_name: str) -> bool:
    """Secret Manager의 시크릿 버전을 업데이트합니다."""
    try:
        # 시크릿 존재 여부 확인
        check_cmd = f"gcloud secrets describe {SECRET_NAME} --project={PROJECT_ID}"
        result = subprocess.run(check_cmd, shell=True, capture_output=True, text=True)

        if result.returncode != 0:
            # 시크릿이 없으면 새로 생성
            logger.info(f"🔐 Creating new secret: {SECRET_NAME}")
            create_cmd = f"gcloud secrets create {SECRET_NAME} --replication-policy=automatic --project={PROJECT_ID}"
            subprocess.run(create_cmd, shell=True, check=True)

        # 새 버전 추가
        logger.info(f"🔄 Adding new version to secret: {SECRET_NAME}")
        add_version_cmd = f"printf '%s' '{corpus_name}' | gcloud secrets versions add {SECRET_NAME} --data-file=- --project={PROJECT_ID}"
        subprocess.run(add_version_cmd, shell=True, check=True)

        logger.info(f"✅ Secret Manager updated: {SECRET_NAME}")
        return True

    except subprocess.CalledProcessError as e:
        logger.error(f"❌ Failed to update Secret Manager: {e}")
        return False


def build_planner_corpus():
    """Builds or updates the RAG corpus for the Planner"""

    vertexai.init(project=PROJECT_ID, location=LOCATION)

    # 1. Check if corpus exists (optional, but good for idempotency if we could list)
    # For now, we'll just create a new one or let it fail if name collision isn't handled by API
    # The API usually allows multiple corpora with same display name, having different IDs.

    logger.info("🚀 Initializes Vertex AI RAG...")

    embedding_model_config = rag.EmbeddingModelConfig(
        publisher_model=f"projects/{PROJECT_ID}/locations/{LOCATION}/publishers/google/models/text-embedding-004"
    )

    logger.info(f"🏗️ Creating RAG Corpus: {DISPLAY_NAME}...")
    corpus = rag.create_corpus(
        display_name=DISPLAY_NAME,
        embedding_model_config=embedding_model_config,
    )

    logger.info(f"✅ Corpus created with name: {corpus.name}")

    # 2. Import files
    logger.info(f"📥 Importing documents from {KNOWLEDGE_BASE_URI}...")

    try:
        rag.import_files(
            corpus.name,
            paths=[KNOWLEDGE_BASE_URI],
            chunk_size=500,
            chunk_overlap=50,
        )
        logger.info(f"✅ Documents imported successfully.")
        return corpus.name

    except Exception as e:
        logger.error(f"❌ Failed to import documents: {e}")
        # Cleanup if empty?
        raise e


if __name__ == "__main__":
    print(f"🔧 Project: {PROJECT_ID}")
    print(f"🌍 Location: {LOCATION}")
    print(f"📂 Target GCS URI: {KNOWLEDGE_BASE_URI}")
    print("=" * 50)

    corpus_name = build_planner_corpus()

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
    print(f"🎉 RAG Corpus Build Complete!")
    print(f"💾 PLANNER_RAG_CORPUS_NAME={corpus_name}")
    print("=" * 50)
