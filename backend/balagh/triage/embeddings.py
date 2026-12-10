from collections.abc import Iterable, Sequence
from math import hypot, isfinite
from typing import Protocol

EMBEDDING_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


class EmbeddingUnavailable(RuntimeError):
    pass


class EmbeddingProvider(Protocol):
    def embed(self, texts: list[str]) -> Iterable[Sequence[float]]: ...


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


def semantic_similarities(
    provider: EmbeddingProvider, query: str, candidates: list[str]
) -> list[float]:
    texts = [query, *candidates]
    try:
        vectors = [tuple(map(float, vector)) for vector in provider.embed(texts)]
        norms = [hypot(*vector) for vector in vectors]
    except (TypeError, ValueError, OverflowError):
        raise EmbeddingUnavailable(
            "The embedding provider returned invalid vectors."
        ) from None
    if (
        len(vectors) != len(texts)
        or any(len(vector) != len(vectors[0]) for vector in vectors)
        or any(not isfinite(norm) or norm == 0 for norm in norms)
    ):
        raise EmbeddingUnavailable("The embedding provider returned invalid vectors.")

    query_unit = [value / norms[0] for value in vectors[0]]
    return [
        min(1.0, max(0.0, sum(a * (b / norm) for a, b in zip(query_unit, vector))))
        for vector, norm in zip(vectors[1:], norms[1:], strict=True)
    ]
