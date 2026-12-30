"""Pinned CPU inference. Download only from the explicit provisioning command."""

import hashlib
from functools import lru_cache
from pathlib import Path

import numpy as np
from tokenizers import Tokenizer

MODELS = {
    "dense": (
        "sentence-transformers/all-MiniLM-L6-v2",
        "1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
        "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
        "b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21",
    ),
    "cross": (
        "cross-encoder/ms-marco-MiniLM-L-6-v2",
        "233902d25c440f23af6f7d6e94d2946bac0bee0a",
        "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
        "c80a8b34256ea453093d612e3ac48d3d965a0c0a48c7906709af8b8e28461bf9",
    ),
}
DENSE_ID = "minilm:" + MODELS["dense"][3]


def verified(folder, kind, download=False):
    name, revision, token_hash, model_hash = MODELS[kind]
    for suffix, source, expected in [
        ("json", "tokenizer.json", token_hash),
        ("onnx", "onnx/model_quint8_avx2.onnx", model_hash),
    ]:
        target = Path(folder) / (kind + "." + suffix)
        if (
            target.is_file()
            and hashlib.sha256(target.read_bytes()).hexdigest() == expected
        ):
            continue
        if not download:
            raise RuntimeError(
                "Missing or unverified retrieval model. Run python -m rag.models."
            )
        import httpx

        response = httpx.get(
            f"https://huggingface.co/{name}/resolve/{revision}/{source}",
            follow_redirects=True,
            timeout=120,
        )
        response.raise_for_status()
        if hashlib.sha256(response.content).hexdigest() != expected:
            raise RuntimeError("Model checksum mismatch")
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix("." + suffix + ".part")
        tmp.write_bytes(response.content)
        tmp.replace(target)


class Encoder:
    def __init__(self, folder, kind):
        import onnxruntime as ort

        verified(folder, kind)
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            str(Path(folder) / (kind + ".onnx")),
            options,
            providers=["CPUExecutionProvider"],
        )
        self.tokenizer = Tokenizer.from_file(str(Path(folder) / (kind + ".json")))
        self.tokenizer.enable_padding()
        self.tokenizer.enable_truncation(max_length=256 if kind == "dense" else 384)
        self.kind = kind

    def predict(self, inputs):
        results = []
        for start in range(0, len(inputs), 16):
            batch = self.tokenizer.encode_batch(inputs[start : start + 16])
            mask = np.asarray([b.attention_mask for b in batch], dtype=np.int64)
            data = {
                "input_ids": np.asarray([b.ids for b in batch], dtype=np.int64),
                "attention_mask": mask,
                "token_type_ids": np.asarray(
                    [b.type_ids for b in batch], dtype=np.int64
                ),
            }
            hidden = self.session.run(None, data)[0]
            if self.kind == "dense":
                pooled = (hidden * mask[:, :, None].astype(np.float32)).sum(1)
                results.extend(
                    (
                        pooled
                        / np.maximum(
                            np.linalg.norm(pooled, axis=1, keepdims=True), 1e-9
                        )
                    ).tolist()
                )
            else:
                results.extend(hidden[:, 0].tolist())
        return results


@lru_cache(maxsize=2)
def encoder(folder, kind):
    return Encoder(folder, kind)


if __name__ == "__main__":
    import sys

    for kind in MODELS:
        verified(sys.argv[1] if len(sys.argv) > 1 else ".models", kind, True)


@lru_cache(maxsize=1)
def counter(folder):
    if not folder:
        # UTF-8 bytes conservatively bound byte-pair token counts offline.
        return lambda text: len(text.encode())
    verified(folder, "dense")
    tokenizer = Tokenizer.from_file(str(Path(folder) / "dense.json"))
    tokenizer.no_padding()
    tokenizer.no_truncation()
    return lambda text: len(tokenizer.encode(text).ids)
