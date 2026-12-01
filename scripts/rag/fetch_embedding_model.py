#!/usr/bin/env python3
"""Download an embedding model for workspace search (docs/RAG.md) and check its hashes.

The weights are not committed. See docs/RAG.md for each model's licence. Stdlib only.

    python3 scripts/rag/fetch_embedding_model.py DIRECTORY [MODEL]
then set RAG_EMBED_DIR=DIRECTORY. MODEL defaults to the one the app uses.
"""

import hashlib
import os
import sys
import urllib.request
from pathlib import Path

#: local file name -> (path in the repository, sha256), per model
MODELS = {
    "all-MiniLM-L6-v2": (
        "sentence-transformers/all-MiniLM-L6-v2",
        "1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
        {
            "model.onnx": (
                "onnx/model.onnx",
                "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452",
            ),
            "tokenizer.json": (
                "tokenizer.json",
                "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
            ),
        },
    ),
    "bge-small-en-v1.5": (
        "BAAI/bge-small-en-v1.5",
        "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
        {
            "model.onnx": (
                "onnx/model.onnx",
                "828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35",
            ),
            "tokenizer.json": (
                "tokenizer.json",
                "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
            ),
        },
    ),
}
DEFAULT = "bge-small-en-v1.5"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    if len(sys.argv) not in (2, 3) or (len(sys.argv) == 3 and sys.argv[2] not in MODELS):
        print(__doc__, file=sys.stderr)
        print("MODEL is one of:", ", ".join(MODELS), file=sys.stderr)
        return 2
    repo, revision, files = MODELS[sys.argv[2] if len(sys.argv) == 3 else DEFAULT]
    target = Path(sys.argv[1]).expanduser()
    target.mkdir(parents=True, exist_ok=True)
    for name, (remote, expected) in files.items():
        path = target / name
        if path.is_file() and sha256(path) == expected:
            print(f"{name}: already there")
            continue
        url = f"https://huggingface.co/{repo}/resolve/{revision}/{remote}"
        partial = path.with_suffix(".partial")
        with urllib.request.urlopen(url, timeout=300) as response, partial.open("wb") as out:
            while block := response.read(1 << 20):
                out.write(block)
        if sha256(partial) != expected:
            partial.unlink()
            print(f"{name}: hash mismatch, not kept", file=sys.stderr)
            return 1
        os.replace(partial, path)
        print(f"{name}: downloaded and verified")
    return 0


if __name__ == "__main__":
    sys.exit(main())
