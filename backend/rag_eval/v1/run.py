"""Retrieval eval on synthetic workspaces (docs/RAG.md, "Eval").

    uv run python -m rag_eval.run check       # gold phrases name exactly one chunk (no model)
    uv run python -m rag_eval.run calibrate   # choose the threshold, calibration set only
    uv run python -m rag_eval.run freeze      # write FROZEN.sha256
    uv run python -m rag_eval.run run         # refuses unless the frozen files are unchanged

calibrate and run need RAG_EMBED_DIR and RAG_EVAL_DATABASE_URL (a database whose name ends in
_eval; it is created, migrated and filled with made-up users and files).

No language model is used. Answers come from a script that quotes the sentence, among the
sources the server sends, closest to the question by embedding. So "citation accuracy" is how
often that script ends up citing the right chunk through the real route, and refusals come from
the similarity threshold alone. Neither says how a real model would do.
"""

import asyncio
import base64
import hashlib
import json
import os
import re
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
MANIFEST = HERE / "FROZEN.sha256"
FROZEN = [
    "rag_eval/questions.json",
    "rag_eval/calibration.json",
    "rag_eval/run.py",
    "app/rag/extract.py",
    "app/rag/chunk.py",
    "app/rag/index.py",
    "app/rag/retrieve.py",
    "app/rag/answer.py",
    "app/rag/onnx_embedder.py",
]
KS = (1, 3, 6, 10)
MRR_DEPTH = 20
#: each workspace of questions.json lists 6 questions near its topics, then 4 unrelated ones
NEAR_PER_WORKSPACE = 6
#: calibration rule, fixed before calibrating: the highest threshold (steps of 0.01) that
#: still lets through this share of the answerable calibration questions
KEEP_ANSWERABLE = 0.95


def load(name: str) -> dict:
    return json.loads((HERE / name).read_text())


def states(spec: dict) -> bytes:
    from pycrdt import Array, Doc, Map, XmlElement, XmlFragment, XmlText

    doc = Doc()
    if spec["kind"] == "sheet":
        cells = doc.get("cells", type=Map)
        for r, row in enumerate(spec["rows"], start=1):
            for c, value in enumerate(row):
                cells[f"{chr(ord('A') + c)}{r}"] = value
    else:
        fragment = doc.get("default", type=XmlFragment)
        for text in spec["paragraphs"]:
            fragment.children.append(XmlElement("paragraph", contents=[XmlText(text)]))
        comments = doc.get("comments", type=Array)
        for n, text in enumerate(spec.get("comments", [])):
            comments.append(Map({"id": f"c{n}", "author": "Member", "text": text}))
    return doc.get_update()


def chunks_of(spec: dict) -> list:
    from app.rag.chunk import chunk_segments
    from app.rag.extract import doc_segments, sheet_segments

    extract = sheet_segments if spec["kind"] == "sheet" else doc_segments
    return chunk_segments(extract(states(spec)))


def is_gold(content: str, gold: str) -> bool:
    return gold.casefold() in content.casefold()


def check() -> None:
    for name in ("calibration.json", "questions.json"):
        total_chunks = questions = 0
        for workspace in load(name)["workspaces"]:
            files = {f["name"]: chunks_of(f) for f in workspace["files"]}
            total_chunks += sum(map(len, files.values()))
            for item in workspace["answerable"]:
                matching = [c for c in files[item["file"]] if is_gold(c.text, item["gold"])]
                if len(matching) != 1:
                    raise SystemExit(f"{name}: {len(matching)} chunks match {item['gold']!r}")
            questions += len(workspace["answerable"]) + len(workspace["unanswerable"])
        print(f"{name}: {total_chunks} chunks, {questions} questions, every gold phrase is unique")


def manifest() -> str:
    return "".join(
        f"{hashlib.sha256((BACKEND / p).read_bytes()).hexdigest()}  {p}\n" for p in FROZEN
    )


def prepare_database() -> None:
    url = os.environ.get("RAG_EVAL_DATABASE_URL", "")
    if not url.rsplit("/", 1)[-1].endswith("_eval"):
        raise SystemExit("RAG_EVAL_DATABASE_URL must be set and its database must end in _eval")
    os.environ["DATABASE_URL"] = url
    # throwaway secrets for this process only
    os.environ["APP_SECRET"] = os.urandom(32).hex()
    os.environ["WS_TICKET_SECRET"] = os.urandom(32).hex()
    os.environ["KEY_ENCRYPTION_KEY"] = base64.b64encode(os.urandom(32)).decode()
    os.environ["RATE_LIMIT_IP_MAX"] = "0"
    os.environ["RATE_LIMIT_EMAIL_MAX"] = "0"

    import asyncpg

    async def create() -> None:
        base, name = url.replace("+asyncpg", "").rsplit("/", 1)
        admin = await asyncpg.connect(base + "/postgres")
        try:
            if not await admin.fetchval("select 1 from pg_database where datname = $1", name):
                await admin.execute(f'CREATE DATABASE "{name}"')
        finally:
            await admin.close()

    asyncio.run(create())
    from app.config import Settings

    Settings.model_config["env_file"] = None
    from alembic.config import Config

    from alembic import command

    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    command.upgrade(config, "head")


class Extractive:
    """The scripted answerer: quotes the given sentence nearest to the question."""

    name = model = "scripted-extractive"

    def __init__(self, embedder) -> None:
        self.embedder = embedder

    async def complete(self, system: str, user: str, max_tokens: int):
        from app.council.adapters.base import Completion

        blocks = dict(
            re.findall(
                r'<untrusted_source id="([^"]+)">\n(.*?)\n</untrusted_source>', user, re.DOTALL
            )
        )
        question = blocks.pop("question")
        candidates = [
            (label, sentence.strip())
            for label, body in blocks.items()
            for sentence in re.split(r"\n|(?<=[.!?]) ", body.split("\n", 1)[1])
            if len(sentence.strip()) >= 8
        ]
        vectors = self.embedder.embed([question] + [s for _, s in candidates])
        scores = [sum(a * b for a, b in zip(vectors[0], v, strict=True)) for v in vectors[1:]]
        label, sentence = candidates[scores.index(max(scores))]
        reply = {
            "found": True,
            "answer": sentence,
            "citations": [{"source": label, "quote": sentence}],
        }
        return Completion(json.dumps(reply), 0, 0, self.model)


async def build(data: dict, embedder) -> list[dict]:
    """One user and workspace per synthetic workspace, indexed through the real indexer."""
    from httpx import ASGITransport, AsyncClient
    from sqlalchemy.dialects.postgresql import insert

    from app.council.adapters import get_adapter_factory
    from app.db import SessionLocal
    from app.main import app
    from app.models import DocState, Provider
    from app.rag.index import refresh_workspace
    from app.routers.rag import get_embedder

    answerer = Extractive(embedder)
    app.dependency_overrides[get_embedder] = lambda: embedder
    app.dependency_overrides[get_adapter_factory] = lambda: (
        lambda keys: dict.fromkeys(Provider, answerer)
    )
    built = []
    for spec in data["workspaces"]:
        client = AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://eval",
            headers={"X-Requested-With": "coedit"},
        )
        user = (
            await client.post(
                "/api/auth/register",
                json={
                    "email": f"eval-{uuid.uuid4().hex[:12]}@example.com",
                    "password": uuid.uuid4().hex,
                    "display_name": "Eval",
                },
            )
        ).json()
        made = await client.put(
            "/api/settings/keys/anthropic",
            json={"api_key": "placeholder-never-sent-anywhere"},
        )
        made.raise_for_status()
        workspace = (await client.post("/api/workspaces", json={"name": spec["name"]})).json()
        files = {}
        for f in spec["files"]:
            row = (
                await client.post(
                    f"/api/workspaces/{workspace['id']}/files",
                    json={"name": f["name"], "kind": f["kind"]},
                )
            ).json()
            files[row["id"]] = f["name"]
            async with SessionLocal() as db:
                await db.execute(
                    insert(DocState).values(
                        file_id=uuid.UUID(row["id"]),
                        state=states(f),
                        updated_at=datetime.now(UTC),
                    )
                )
                await db.commit()
        async with SessionLocal() as db:
            await refresh_workspace(db, uuid.UUID(workspace["id"]), embedder)
        built.append(
            {
                "spec": spec,
                "client": client,
                "user_id": uuid.UUID(user["id"]),
                "workspace_id": uuid.UUID(workspace["id"]),
                "files": files,
            }
        )
    return built


async def search(workspace: dict, user_id, question: str, embedder, k: int):
    from app.db import SessionLocal
    from app.rag.retrieve import retrieve

    (vector,) = embedder.embed([question])
    async with SessionLocal() as db:
        return await retrieve(db, user_id, workspace["workspace_id"], question, vector, embedder, k)


def embedder_from_env():
    from app.rag.onnx_embedder import OnnxEmbedder

    return OnnxEmbedder(os.environ["RAG_EMBED_DIR"])


async def calibrate() -> None:
    from app.rag.answer import TOP_K

    embedder = embedder_from_env()
    (workspace,) = await build(load("calibration.json"), embedder)
    best = {}
    for label in ("answerable", "unanswerable"):
        scores = []
        for item in workspace["spec"][label]:
            question = item["q"] if isinstance(item, dict) else item
            hits = await search(workspace, workspace["user_id"], question, embedder, TOP_K)
            scores.append(max(h.similarity for h in hits))
        best[label] = scores
        print(label, " ".join(f"{s:.3f}" for s in sorted(scores)))
    allowed = [
        t / 100
        for t in range(101)
        if sum(s >= t / 100 for s in best["answerable"])
        >= KEEP_ANSWERABLE * len(best["answerable"])
    ]
    threshold = max(allowed)
    refused = sum(s < threshold for s in best["unanswerable"])
    print(
        f"threshold {threshold:.2f}: refuses {refused}/{len(best['unanswerable'])} unanswerable "
        "calibration questions"
    )


async def evaluate() -> None:
    from app.rag.answer import TOP_K
    from app.ratelimit import limiter

    embedder = embedder_from_env()
    started = time.perf_counter()
    workspaces = await build(load("questions.json"), embedder)
    index_seconds = time.perf_counter() - started

    ranks: list[int | None] = []
    answered_right = answered = false_refusals = 0
    near = [0, 0]  # refused, asked
    unrelated = [0, 0]
    leaks = leak_checks = 0
    latencies: list[float] = []
    misses = []
    for workspace in workspaces:
        spec = workspace["spec"]
        questions = [(i["q"], i) for i in spec["answerable"]]
        questions += [(q, None) for q in spec["unanswerable"]]
        for number, (question, gold) in enumerate(questions):
            hits = await search(workspace, workspace["user_id"], question, embedder, MRR_DEPTH)
            # leaks: own results must be own files; other users must get nothing at all
            leaks += sum(str(h.file_id) not in workspace["files"] for h in hits)
            leak_checks += 1
            for other in workspaces:
                if other is not workspace:
                    leaks += len(
                        await search(workspace, other["user_id"], question, embedder, MRR_DEPTH)
                    )
                    leak_checks += 1

            limiter.clear()
            asked = time.perf_counter()
            response = await workspace["client"].post(
                f"/api/workspaces/{workspace['workspace_id']}/ask", json={"question": question}
            )
            latencies.append(time.perf_counter() - asked)
            response.raise_for_status()
            body = response.json()
            leaks += sum(c["file_id"] not in workspace["files"] for c in body["citations"])

            if gold is None:
                index = number - len(spec["answerable"])
                bucket = near if index < NEAR_PER_WORKSPACE else unrelated
                bucket[0] += not body["found"]
                bucket[1] += 1
                continue

            def right(file_name: str, content: str, gold=gold) -> bool:
                return file_name == gold["file"] and is_gold(content, gold["gold"])

            rank = next((n for n, h in enumerate(hits, 1) if right(h.file_name, h.content)), None)
            ranks.append(rank)
            if rank is None or rank > 1:
                misses.append({"question": question, "gold_rank": rank})
            if not body["found"]:
                false_refusals += 1
                continue
            answered += 1
            cited = {c["chunk_id"] for c in body["citations"]}
            gold_ids = {str(h.chunk_id) for h in hits if right(h.file_name, h.content)}
            answered_right += bool(cited & gold_ids)

    total = len(ranks)
    sizes = [sum(len(chunks_of(f)) for f in w["spec"]["files"]) for w in workspaces]
    # what picking k chunks of the workspace at random would score, for one gold chunk
    chance = {
        k: sum(
            len(w["spec"]["answerable"]) * min(k, n) / n
            for w, n in zip(workspaces, sizes, strict=True)
        )
        / total
        for k in KS
    }
    unanswerable = near[1] + unrelated[1]
    results = {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "manifest_sha256": hashlib.sha256(MANIFEST.read_bytes()).hexdigest(),
        "embedder": embedder.id,
        "threshold": embedder.min_similarity,
        "sources_per_answer": TOP_K,
        "workspaces": len(workspaces),
        "chunks": sum(sizes),
        "chunks_per_workspace": sizes,
        "answerable": total,
        "unanswerable": unanswerable,
        **{f"recall_at_{k}": [sum(r is not None and r <= k for r in ranks), total] for k in KS},
        "random_baseline_recall": {str(k): round(chance[k], 3) for k in KS},
        "mrr_at_20": round(sum(1 / r for r in ranks if r) / total, 3),
        "citation_accuracy_scripted_answerer": [answered_right, answered],
        "false_refusals_on_answerable": [false_refusals, total],
        "refused_unanswerable_all": [near[0] + unrelated[0], unanswerable],
        "refused_unanswerable_near_topic": near,
        "refused_unanswerable_unrelated": unrelated,
        "leaks": leaks,
        "leak_checks": leak_checks,
        "indexing_seconds": round(index_seconds, 1),
        "median_ask_seconds_without_a_model": round(sorted(latencies)[len(latencies) // 2], 3),
        "gold_not_ranked_first": misses,
    }
    (HERE / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps(results, indent=2))
    for workspace in workspaces:
        await workspace["client"].aclose()


def main() -> None:
    command_name = sys.argv[1] if len(sys.argv) == 2 else ""
    if command_name == "check":
        check()
    elif command_name == "freeze":
        MANIFEST.write_text(manifest())
        print(manifest(), end="")
        print("manifest sha256:", hashlib.sha256(MANIFEST.read_bytes()).hexdigest())
    elif command_name == "calibrate":
        prepare_database()
        asyncio.run(calibrate())
    elif command_name == "run":
        if not MANIFEST.is_file() or MANIFEST.read_text() != manifest():
            raise SystemExit("The files differ from FROZEN.sha256 (or it is missing): not running.")
        prepare_database()
        asyncio.run(evaluate())
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
