# Local multilingual MiniLM embedding abstraction and normalized cosine-similarity helpers.
from collections.abc import Iterable, Sequence
from math import hypot, isfinite
from typing import Protocol

EMBEDDING_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
EMBEDDING_MODEL_VERSION = f"{EMBEDDING_MODEL}:onnx-384-v1"
EMBEDDING_DIMENSIONS = 384


class EmbeddingUnavailable(RuntimeError):
    pass


class EmbeddingProvider(Protocol):
    def embed(self, texts: list[str]) -> Iterable[Sequence[float]]: ...


# Load the cached multilingual model and encode inputs locally without an API key.
class FastEmbedProvider:
    def __init__(self, *, download: bool = False) -> None:
        self._model = self._load(download=True) if download else None

    @staticmethod
    def _load(*, download: bool = False):
        try:
            from fastembed import TextEmbedding

            return TextEmbedding(
                EMBEDDING_MODEL, threads=1, cuda=False, local_files_only=not download
            )
        except Exception as error:
            raise EmbeddingUnavailable(
                "Install the embeddings extra and cache the multilingual model."
            ) from error

    def embed(self, texts: list[str]) -> list[Sequence[float]]:
        if self._model is None:
            self._model = self._load()
        try:
            return list(self._model.embed(texts, batch_size=16))
        except Exception as error:
            raise EmbeddingUnavailable(
                "Multilingual embedding inference failed."
            ) from error


# Reject malformed, non-finite or zero-length model vectors before using them.
def fixed_dimension_embeddings(
    provider: EmbeddingProvider, texts: list[str],
) -> list[list[float]]:
    try:
        vectors = [list(map(float, vector)) for vector in provider.embed(texts)]
        if len(vectors) == len(texts) and all(
            len(vector) == EMBEDDING_DIMENSIONS and 0 < hypot(*vector) < float("inf")
            and all(isfinite(value) and abs(value) < 1e20 for value in vector)
            for vector in vectors
        ):
            return vectors
    except (TypeError, ValueError, OverflowError):
        pass
    raise EmbeddingUnavailable("The embedding provider returned invalid vectors.")


# Compare each candidate vector to the query by normalized dot product.
def cosine_similarities(vectors: Sequence[Sequence[float]], expected: int) -> list[float]:
    norms = [hypot(*vector) for vector in vectors]
    if (
        not vectors or len(vectors) != expected
        or any(len(vector) != len(vectors[0]) for vector in vectors)
        or any(not isfinite(norm) or norm == 0 for norm in norms)
    ):
        raise EmbeddingUnavailable("The embedding provider returned invalid vectors.")
    query_unit = [value / norms[0] for value in vectors[0]]
    return [
        min(1.0, max(0.0, sum(a * (b / norm) for a, b in zip(query_unit, vector, strict=True))))
        for vector, norm in zip(vectors[1:], norms[1:], strict=True)
    ]


def semantic_similarities(
    provider: EmbeddingProvider, query: str, candidates: list[str],
) -> list[float]:
    texts = [query, *candidates]
    try:
        vectors = [tuple(map(float, vector)) for vector in provider.embed(texts)]
        return cosine_similarities(vectors, len(texts))
    except (TypeError, ValueError, OverflowError):
        raise EmbeddingUnavailable(
            "The embedding provider returned invalid vectors."
        ) from None
