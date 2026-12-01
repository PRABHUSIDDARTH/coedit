#!/usr/bin/env python3
"""Download the embedding model for workspace search (docs/RAG.md) and check its hashes.

sentence-transformers/all-MiniLM-L6-v2, Apache-2.0 as declared on its model card (which also
lists the training datasets, MS MARCO among them; see docs/RAG.md). The weights are not
committed. Stdlib only.

    python3 scripts/rag/fetch_embedding_model.py DIRECTORY
then set RAG_EMBED_DIR=DIRECTORY.
"""

import hashlib
import os
import sys
import urllib.request
from pathlib import Path

REPO = "sentence-transformers/all-MiniLM-L6-v2"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
FILES = {  # local name: (path in the repo, sha256)
    "model.onnx": (
        "onnx/model.onnx",
        "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452",
    ),
    "tokenizer.json": (
        "tokenizer.json",
        "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
    ),
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    target = Path(sys.argv[1]).expanduser()
    target.mkdir(parents=True, exist_ok=True)
    for name, (remote, expected) in FILES.items():
        path = target / name
        if path.is_file() and sha256(path) == expected:
            print(f"{name}: already there")
            continue
        url = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{remote}"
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
