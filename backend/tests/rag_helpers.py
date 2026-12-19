"""Shared by the RAG tests: a deterministic embedder, Yjs states, and a world with canaries."""

import hashlib
import math
import re
import uuid
from datetime import UTC, datetime

from pycrdt import Array, Doc, Map, XmlElement, XmlFragment, XmlText
from sqlalchemy.dialects.postgresql import insert

from app.db import SessionLocal
from app.models import DocState


class FakeEmbedder:
    """Hashed bag of words, normalised: cosine similarity is word overlap. Not a language model."""

    id = "fake-words-v1"
    min_similarity = 0.2
    _DIM = 256

    def embed_query(self, text: str) -> list[float]:
        return self.embed([text])[0]

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for text in texts:
            vector = [0.0] * self._DIM
            for word in re.findall(r"[a-z0-9]+", text.lower()):
                if len(word) > 2 and word not in {"the", "and", "what", "for", "with", "was"}:
                    vector[int(hashlib.sha256(word.encode()).hexdigest(), 16) % self._DIM] += 1
            norm = math.sqrt(sum(v * v for v in vector)) or 1.0
            out.append([v / norm for v in vector])
        return out


def doc_state(*paragraphs: str, comments: tuple[str, ...] = ()) -> bytes:
    doc = Doc()
    fragment = doc.get("default", type=XmlFragment)
    for text in paragraphs:
        fragment.children.append(XmlElement("paragraph", contents=[XmlText(text)]))
    array = doc.get("comments", type=Array)
    for number, text in enumerate(comments):
        array.append(Map({"id": f"c{number}", "author": "Ann", "text": text}))
    return doc.get_update()


def sheet_state(cells: dict[str, str]) -> bytes:
    doc = Doc()
    shared = doc.get("cells", type=Map)
    for key, value in cells.items():
        shared[key] = value
    return doc.get_update()


async def set_state(file_id: str, state: bytes) -> None:
    """What the sync server does when a document changes."""
    now = datetime.now(UTC)
    async with SessionLocal() as db:
        statement = insert(DocState).values(file_id=uuid.UUID(file_id), state=state, updated_at=now)
        await db.execute(
            statement.on_conflict_do_update(
                index_elements=["file_id"], set_={"state": state, "updated_at": now}
            )
        )
        await db.commit()


async def new_file(client, workspace_id: str, name: str, state: bytes, kind: str = "doc") -> str:
    resp = await client.post(
        f"/api/workspaces/{workspace_id}/files", json={"name": name, "kind": kind}
    )
    assert resp.status_code == 201, resp.text
    await set_state(resp.json()["id"], state)
    return resp.json()["id"]


async def append_update(file_id: str, update: bytes) -> None:
    """What the sync server does between snapshots: append a change to the update log."""
    from app.models import DocUpdate

    async with SessionLocal() as db:
        db.add(DocUpdate(file_id=uuid.UUID(file_id), update=update))
        await db.commit()
