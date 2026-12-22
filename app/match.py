import httpx
import numpy as np
from fastapi import HTTPException, status

from app.core import settings

GEMINI_EMBED_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    "gemini-embedding-001:batchEmbedContents"
)
EMBED_DIM = 384
MATCH_THRESHOLD = 0.55

ALIASES: dict[str, str] = {
    "pqc": "post quantum cryptography",
    "qkd": "quantum key distribution",
    "ai ml": "artificial intelligence and machine learning",
    "ai": "artificial intelligence",
    "ml": "machine learning",
    "dl": "deep learning",
    "cv": "computer vision",
    "nlp": "natural language processing",
    "vlsi": "very large scale integration semiconductor circuits",
    "iot": "internet of things",
    "llm": "large language models",
}


# normalize single tags
def normalize_tag(tag: str) -> str:
    cleaned = " ".join(tag.lower().strip().split())
    return ALIASES.get(cleaned, cleaned)

# cleans a whole list of tags using normalize_tag
def normalize_tags(tags: list[str] | None) -> list[str]:
    if not tags:
        return []
    seen: set[str] = set() # set creates a collection that dosent allow duplicates
    out: list[str] = []
    for raw in tags:
        if not isinstance(raw, str):
            continue
        norm = normalize_tag(raw)
        if norm and norm not in seen:
            seen.add(norm)
            out.append(norm)
    return out


def is_embedding_cache_valid(cache: dict | None, norm_tags: list[str]) -> bool:
    if not isinstance(cache, dict):
        return False
    return (
        cache.get("tags") == norm_tags
        and isinstance(cache.get("vectors"), list)
        and len(cache["vectors"]) == len(norm_tags)
    )

# normalize the vectors to 1 as stated in code
def _l2_normalize(vec: list[float]) -> list[float]:
    arr = np.asarray(vec, dtype=np.float32)
    norm = float(np.linalg.norm(arr))
    if norm == 0.0:
        return arr.tolist()
    return (arr / norm).tolist()


def fetch_gemini_embeddings(texts: list[str]) -> dict[str, list[float]]:
    """Batch-embed unique normalized tag strings via gemini-embedding-001."""
    if not texts:
        return {}
    if not settings.GEMINI_API_KEY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Matchmaking service is not configured (missing GEMINI_API_KEY).",
        )

    result: dict[str, list[float]] = {}
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": settings.GEMINI_API_KEY,
    }

    # Gemini batchEmbedContents allows up to 100 items per call
    with httpx.Client(timeout=20.0) as client:
        for i in range(0, len(texts), 100):
            chunk = texts[i : i + 100]
            payload = {
                "requests": [
                    {
                        "model": "models/gemini-embedding-001",
                        "content": {"parts": [{"text": text}]},
                        "taskType": "SEMANTIC_SIMILARITY",
                        "outputDimensionality": EMBED_DIM,
                    }
                    for text in chunk
                ]
            }

            try:
                resp = client.post(GEMINI_EMBED_URL, headers=headers, json=payload)
            except httpx.HTTPError:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Failed to reach Gemini API for tag embeddings.",
                )

            if resp.status_code != 200:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Failed to generate tag embeddings from Gemini API.",
                )

            data = resp.json()
            embeddings = data.get("embeddings", [])

            if len(embeddings) != len(chunk):
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Unexpected embedding response from Gemini API.",
                )

            for text, emb in zip(chunk, embeddings):
                result[text] = _l2_normalize(emb["values"])

    return result


def compute_match_score(
    student_vectors: list[list[float]],
    pi_vectors: list[list[float]],
) -> float:
    if not student_vectors or not pi_vectors:
        return 0.0

    s_mat = np.asarray(student_vectors, dtype=np.float32)
    p_mat = np.asarray(pi_vectors, dtype=np.float32)

    similarity = s_mat @ p_mat.T
    best_scores = similarity.max(axis=1)
    mean_score = float(best_scores.mean())
    coverage = float(np.mean(best_scores >= MATCH_THRESHOLD))
    final_score = 0.8 * mean_score + 0.2 * coverage
    return round(float(final_score), 4)