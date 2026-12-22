# Local CPU adapter for the pinned multilingual E5 model, with query/passage inputs and token-aware encoding.
from pathlib import Path
from typing import Literal, Protocol

from balagh.triage.embeddings import EmbeddingUnavailable

E5_REPOSITORY = "intfloat/multilingual-e5-small"
E5_REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
E5_VERSION = f"{E5_REPOSITORY}@{E5_REVISION}:onnx-mean-l2"
E5_LIMIT = 512
E5_BATCH_SIZE = 8
InputKind = Literal["query", "passage"]


class JeninEmbeddings(Protocol):
    def offsets(self, value: str) -> list[tuple[int, int]]: ...

    def length(self, kind: InputKind, value: str) -> int: ...

    def encode(self, kind: InputKind, texts: list[str]) -> list[list[float]]: ...


# Load the cached tokenizer and ONNX encoder for normalized local embeddings.
class E5Worker:
    def __init__(self, cache: Path, *, allow_download: bool = False) -> None:
        self.cache = cache
        self.allow_download = allow_download
        self._tokenizer = None
        self._model = None

    def _file(self, name: str) -> str:
        from huggingface_hub import hf_hub_download

        return hf_hub_download(
            E5_REPOSITORY, name, revision=E5_REVISION, cache_dir=self.cache,
            local_files_only=not self.allow_download, token=False,
        )

    def _get_tokenizer(self):
        if self._tokenizer is None:
            try:
                from tokenizers import Tokenizer

                tokenizer = Tokenizer.from_file(self._file("tokenizer.json"))
                tokenizer.no_truncation()
                tokenizer.no_padding()
                self._tokenizer = tokenizer
            except Exception as error:
                raise EmbeddingUnavailable("The pinned E5 tokenizer is unavailable.") from error
        return self._tokenizer

    def offsets(self, value: str) -> list[tuple[int, int]]:
        return self._get_tokenizer().encode(value, add_special_tokens=False).offsets

    def length(self, kind: InputKind, value: str) -> int:
        return len(self._get_tokenizer().encode(f"{kind}: {value}").ids)

    def _get_model(self):
        if self._model is None:
            import onnxruntime as ort

            options = ort.SessionOptions()
            options.intra_op_num_threads = 1
            options.inter_op_num_threads = 1
            self._model = ort.InferenceSession(
                self._file("onnx/model.onnx"), options, providers=["CPUExecutionProvider"],
            )
        return self._model

    def encode(self, kind: InputKind, texts: list[str]) -> list[list[float]]:
        vectors = []
        try:
            import numpy as np

            tokenizer = self._get_tokenizer()
            for start in range(0, len(texts), E5_BATCH_SIZE):
                batch = tokenizer.encode_batch([f"{kind}: {value}" for value in texts[start:start + E5_BATCH_SIZE]])
                width = max(len(item.ids) for item in batch)
                if width > E5_LIMIT:
                    raise EmbeddingUnavailable("The prefixed E5 input exceeds 512 tokens.")
                model = self._get_model()
                pad = tokenizer.token_to_id("<pad>")
                ids = np.full((len(batch), width), pad, dtype=np.int64)
                mask = np.zeros_like(ids)
                for row, item in enumerate(batch):
                    ids[row, :len(item.ids)] = item.ids
                    mask[row, :len(item.ids)] = 1
                inputs = {"input_ids": ids, "attention_mask": mask}
                if any(field.name == "token_type_ids" for field in model.get_inputs()):
                    inputs["token_type_ids"] = np.zeros_like(ids)
                [hidden] = model.run(["last_hidden_state"], inputs)
                pooled = (hidden * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1, keepdims=True)
                norms = np.linalg.norm(pooled, axis=1, keepdims=True)
                if pooled.shape[1] != 384 or not np.isfinite(norms).all() or (norms == 0).any():
                    raise EmbeddingUnavailable("The E5 model returned invalid vectors.")
                vectors.extend((pooled / norms).tolist())
        except EmbeddingUnavailable:
            raise
        except Exception as error:
            raise EmbeddingUnavailable("The pinned CPU E5 model is unavailable.") from error
        return vectors
