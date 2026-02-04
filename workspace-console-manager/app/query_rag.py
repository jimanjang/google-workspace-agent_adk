import os
import dotenv
import vertexai
from vertexai.preview import rag
import logging

dotenv.load_dotenv()

logger = logging.getLogger("planner_rag")

PROJECT_ID = os.getenv("GOOGLE_CLOUD_PROJECT")
LOCATION = "asia-northeast3"  # Must match corpus creation location
CORPUS_NAME = os.getenv("PLANNER_RAG_CORPUS_NAME")

# Initialize once
if PROJECT_ID:
    vertexai.init(project=PROJECT_ID, location=LOCATION)


def retrieve_planning_context(query: str) -> str:
    """
    Retrieves relevant context from the Planner RAG Corpus.
    Returns a string containing the retrieved text segments.
    """
    if not CORPUS_NAME:
        logger.warning("⚠️ PLANNER_RAG_CORPUS_NAME is not set. Skipping RAG retrieval.")
        return ""

    try:
        response = rag.retrieval_query(
            rag_resources=[
                rag.RagResource(
                    rag_corpus=CORPUS_NAME,
                )
            ],
            text=query,
            similarity_top_k=3,
            vector_distance_threshold=0.5,
        )

        contexts = []
        if response.contexts and response.contexts.contexts:
            for ctx in response.contexts.contexts:
                # Basic cleanup
                text = ctx.text.strip()
                if text:
                    contexts.append(text)

        if not contexts:
            return ""

        return "\n\n---\n\n".join(contexts)

    except Exception as e:
        logger.error(f"❌ RAG Retrieval failed: {e}")
        return ""
