"""Eval 3 (PROTOCOL.md).

    uv run python -m rag_eval.run check       # data checks, no model
    uv run python -m rag_eval.run calibrate   # compare the embedders and choose each floor
    uv run python -m rag_eval.run freeze      # write FROZEN.sha256
    uv run python -m rag_eval.run run         # refuses unless the frozen files are unchanged

calibrate needs RAG_EMBED_DIR_MINILM and RAG_EMBED_DIR_BGE; run needs RAG_EMBED_DIR (the
chosen model). Both need RAG_EVAL_DATABASE_URL: a database on a throwaway server whose name
ends in _eval. It is created, migrated and filled with made-up users.

No language model is used: a script quotes the retrieved sentence nearest to the question and
NEVER ABSTAINS. So in `run` a refusal comes from the floor or the citation check, how often a
real model would abstain is not measured, and citation accuracy says nothing about how a model
would cite.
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

from rag_eval import dataset, rules

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
MANIFEST = HERE / "FROZEN.sha256"
FROZEN = [
    "rag_eval/PROTOCOL.md",
    "rag_eval/eval.txt",
    "rag_eval/calibration.txt",
    "rag_eval/calibration_result.json",
    "rag_eval/dataset.py",
    "rag_eval/rules.py",
    "rag_eval/run.py",
    "app/council/prompts.py",
    "app/rag/extract.py",
    "app/rag/chunk.py",
    "app/rag/index.py",
    "app/rag/retrieve.py",
    "app/rag/answer.py",
    "app/rag/embed.py",
    "app/rag/onnx_embedder.py",
    "app/rag/usage.py",
    "app/routers/rag.py",
]
KS = (1, 3, 6, 10)
MRR_DEPTH = 20
MIN_CHUNKS = 30
INCUMBENT = "all-MiniLM-L6-v2"
DIRECTORIES = {
    "all-MiniLM-L6-v2": "RAG_EMBED_DIR_MINILM",
    "bge-small-en-v1.5": "RAG_EMBED_DIR_BGE",
}


def manifest() -> str:
    return "".join(
        f"{hashlib.sha256((BACKEND / p).read_bytes()).hexdigest()}  {p}\n" for p in FROZEN
    )


def check_eval_unchanged() -> None:
    expected = (HERE / "FROZEN_EVAL.sha256").read_text().split()[0]
    if hashlib.sha256((HERE / "eval.txt").read_bytes()).hexdigest() != expected:
        raise SystemExit("eval.txt differs from FROZEN_EVAL.sha256")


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
    # settings of the run named in the protocol: they change no retrieval
    os.environ["RAG_DAILY_QUESTIONS"] = "10000"
    os.environ["COUNCIL_FAKE"] = "0"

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
    """The scripted answerer: quotes the given sentence nearest to the question. It never
    abstains."""

    name = model = "scripted-extractive"

    def __init__(self, embedder) -> None:
        from decimal import Decimal

        from app.council.prices import Price

        self.embedder = embedder
        self.price = Price(Decimal(0), Decimal(0))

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
        query = self.embedder.embed_query(question)
        vectors = self.embedder.embed([s for _, s in candidates])
        scores = [sum(a * b for a, b in zip(query, v, strict=True)) for v in vectors]
        label, sentence = candidates[scores.index(max(scores))]
        reply = {
            "found": True,
            "answer": sentence,
            "citations": [{"source": label, "quote": sentence}],
        }
        return Completion(json.dumps(reply), 0, 0, self.model)


async def build(specs: list[dict], embedder) -> list[dict]:
    """One user and workspace per synthetic workspace, indexed by the real indexer."""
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
    for spec in specs:
        client = AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://eval",
            headers={"X-Requested-With": "coedit"},
        )
        user = await client.post(
            "/api/auth/register",
            json={
                "email": f"eval-{uuid.uuid4().hex[:12]}@example.com",
                "password": uuid.uuid4().hex,
                "display_name": "Eval",
            },
        )
        user.raise_for_status()
        key = await client.put(
            "/api/settings/keys/anthropic", json={"api_key": "placeholder-never-sent-anywhere"}
        )
        key.raise_for_status()
        made = await client.post("/api/workspaces", json={"name": spec["name"]})
        made.raise_for_status()
        workspace_id = made.json()["id"]
        switched = await client.patch(
            f"/api/workspaces/{workspace_id}/rag-settings", json={"hosted_answers": True}
        )
        switched.raise_for_status()
        files = {}
        for f in spec["files"]:
            row = await client.post(
                f"/api/workspaces/{workspace_id}/files",
                json={"name": f["name"], "kind": f["kind"]},
            )
            row.raise_for_status()
            files[row.json()["id"]] = f["name"]
            async with SessionLocal() as db:
                await db.execute(
                    insert(DocState).values(
                        file_id=uuid.UUID(row.json()["id"]),
                        state=dataset.state(f),
                        updated_at=datetime.now(UTC),
                    )
                )
                await db.commit()
        async with SessionLocal() as db:
            stats = await refresh_workspace(db, uuid.UUID(workspace_id), embedder)
        if stats.unreadable or stats.indexed != len(files):
            raise SystemExit(f"indexing failed for {spec['name']}")
        built.append(
            {
                "spec": spec,
                "client": client,
                "user_id": uuid.UUID(user.json()["id"]),
                "workspace_id": uuid.UUID(workspace_id),
                "files": files,
            }
        )
    return built


async def search(workspace: dict, user_id, question: str, embedder, k: int):
    from app.db import SessionLocal
    from app.rag.retrieve import retrieve

    vector = embedder.embed_query(question)
    async with SessionLocal() as db:
        return await retrieve(db, user_id, workspace["workspace_id"], question, vector, embedder, k)


def items(spec: dict) -> list[tuple[str, dict | None, str]]:
    """(question, gold or None, "answerable" | "near" | "unrelated")"""
    out = [(a["q"], a, "answerable") for a in spec["answerable"]]
    return out + [(q, None, kind) for kind in ("near", "unrelated") for q in spec[kind]]


async def gate_question(workspace: dict, question: str, answerable: bool, embedder):
    """The question with the gate's score: over exactly the chunks the app would send."""
    from app.rag.answer import TOP_K

    hits = await search(workspace, workspace["user_id"], question, embedder, TOP_K)
    score = max((h.similarity for h in hits), default=-1.0)
    return rules.Question(workspace["spec"]["name"], answerable, round(score, 6))


def rank_of_gold(hits: list, gold: dict) -> int | None:
    return next(
        (
            n
            for n, h in enumerate(hits, 1)
            if h.file_name == gold["file"] and dataset.is_gold(h.content, gold["gold"])
        ),
        None,
    )


async def calibrate_one(name: str) -> dict:
    from app.rag.onnx_embedder import SPECS, OnnxEmbedder

    embedder = OnnxEmbedder(os.environ[DIRECTORIES[name]], SPECS[name])
    workspaces = await build(dataset.parse(HERE / "calibration.txt"), embedder)
    questions, ranks = [], []
    for workspace in workspaces:
        for question, gold, _ in items(workspace["spec"]):
            questions.append(await gate_question(workspace, question, gold is not None, embedder))
            if gold is not None:
                hits = await search(workspace, workspace["user_id"], question, embedder, MRR_DEPTH)
                ranks.append(rank_of_gold(hits, gold))
        await workspace["client"].aclose()
    floor = rules.choose_floor(questions)
    wrong, reach, answerable, unanswerable = rules.counts(floor, questions)
    scores = {
        label: sorted(q.score for q in questions if q.answerable is value)
        for label, value in (("answerable", True), ("unanswerable", False))
    }
    return {
        "embedder": embedder.id,
        "floor": floor,
        "wrong_refusals": [wrong, answerable],
        "unanswerable_reach_model": [reach, unanswerable],
        "held_out_wrong_refusals": list(rules.held_out_wrong(questions)),
        "recall_at_1": [sum(r == 1 for r in ranks), len(ranks)],
        "mrr_at_20": round(sum(1 / r for r in ranks if r) / len(ranks), 3),
        "scores": scores,
    }


async def calibrate() -> None:
    results = {name: await calibrate_one(name) for name in DIRECTORIES}
    chosen = rules.choose_model(
        {name: r["unanswerable_reach_model"][0] for name, r in results.items()}, INCUMBENT
    )
    result = {
        "calibration_sha256": hashlib.sha256((HERE / "calibration.txt").read_bytes()).hexdigest(),
        "max_wrong_share": str(rules.MAX_WRONG),
        "chosen": {"model": chosen, "floor": results[chosen]["floor"]},
        "candidates": results,
    }
    (HERE / "calibration_result.json").write_text(json.dumps(result, indent=1) + "\n")
    for name, found in results.items():
        print(name, json.dumps({k: v for k, v in found.items() if k != "scores"}))
    print("chosen:", json.dumps(result["chosen"]))


def share(successes: int, total: int) -> dict:
    low, high = rules.wilson(successes, total)
    return {
        "count": successes,
        "of": total,
        "share": round(successes / total, 3) if total else None,
        "wilson95": [round(low, 3), round(high, 3)],
    }


async def evaluate() -> None:
    from app.rag.answer import TOP_K
    from app.rag.onnx_embedder import DEFAULT, OnnxEmbedder
    from app.ratelimit import limiter

    chosen = json.loads((HERE / "calibration_result.json").read_text())["chosen"]
    if (chosen["model"], chosen["floor"]) != (DEFAULT.name, DEFAULT.min_similarity):
        raise SystemExit("the app does not use the chosen model and floor")
    embedder = OnnxEmbedder(os.environ["RAG_EMBED_DIR"])
    specs = dataset.parse(HERE / "eval.txt")
    sizes = [sum(len(dataset.chunks_of(f)) for f in s["files"]) for s in specs]
    started = time.perf_counter()
    workspaces = await build(specs, embedder)
    index_seconds = time.perf_counter() - started

    ranks: list[int | None] = []
    chance = dict.fromkeys(KS, 0.0)
    answered = cited_right = 0
    wrong = {"below_floor": 0, "citation_check_or_other": 0}
    reach = {"near": [0, 0], "unrelated": [0, 0]}
    sent_with_gold = sent_answerable = 0
    leaks = leak_checks = disagreements = 0
    latencies: list[float] = []
    wrongly_refused, skipped_unanswerable = [], []
    for workspace, size in zip(workspaces, sizes, strict=True):
        for question, gold, kind in items(workspace["spec"]):
            hits = await search(workspace, workspace["user_id"], question, embedder, MRR_DEPTH)
            leaks += sum(str(h.file_id) not in workspace["files"] for h in hits)
            leak_checks += 1
            for other in workspaces:
                if other is not workspace:
                    leaks += len(
                        await search(workspace, other["user_id"], question, embedder, MRR_DEPTH)
                    )
                    leak_checks += 1
            gate = await gate_question(workspace, question, gold is not None, embedder)

            limiter.clear()
            asked = time.perf_counter()
            response = await workspace["client"].post(
                f"/api/workspaces/{workspace['workspace_id']}/ask", json={"question": question}
            )
            latencies.append(time.perf_counter() - asked)
            response.raise_for_status()
            body = response.json()
            leaks += sum(c["file_id"] not in workspace["files"] for c in body["citations"])
            reached = body["reason"] != "weak_evidence"
            # the app's gate and the protocol's rule must say the same
            disagreements += reached != (gate.score >= chosen["floor"] - 1e-9)

            if gold is None:
                reach[kind][0] += reached
                reach[kind][1] += 1
                if not reached:
                    skipped_unanswerable.append(question)
                continue
            rank = rank_of_gold(hits, gold)
            ranks.append(rank)
            for k in KS:
                chance[k] += min(k, size) / size
            if reached:
                sent_answerable += 1
                sent_with_gold += rank is not None and rank <= TOP_K
            if not body["found"]:
                wrong["citation_check_or_other" if reached else "below_floor"] += 1
                wrongly_refused.append({"question": question, "reason": body["reason"]})
                continue
            answered += 1
            gold_ids = {
                str(h.chunk_id)
                for h in hits
                if h.file_name == gold["file"] and dataset.is_gold(h.content, gold["gold"])
            }
            cited_right += bool({c["chunk_id"] for c in body["citations"]} & gold_ids)

    answerable = len(ranks)
    unanswerable = reach["near"][1] + reach["unrelated"][1]
    results = {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "manifest_sha256": hashlib.sha256(MANIFEST.read_bytes()).hexdigest(),
        "embedder": embedder.id,
        "floor": chosen["floor"],
        "sources_per_answer": TOP_K,
        "workspaces": len(specs),
        "chunks_per_workspace": sizes,
        "wrong_refusals": share(sum(wrong.values()), answerable),
        "wrong_refusals_below_floor": share(wrong["below_floor"], answerable),
        "wrong_refusals_citation_check_or_other": share(
            wrong["citation_check_or_other"], answerable
        ),
        "unanswerable_reach_model": share(reach["near"][0] + reach["unrelated"][0], unanswerable),
        "unanswerable_near_reach_model": share(*reach["near"]),
        "unanswerable_unrelated_reach_model": share(*reach["unrelated"]),
        "answerable_sent_with_gold_chunk": share(sent_with_gold, sent_answerable),
        **{
            f"recall_at_{k}": share(sum(r is not None and r <= k for r in ranks), answerable)
            for k in KS
        },
        "random_baseline_recall": {str(k): round(chance[k] / answerable, 3) for k in KS},
        "mrr_at_20": round(sum(1 / r for r in ranks if r) / answerable, 3),
        "citation_accuracy_scripted_answerer": share(cited_right, answered),
        "leaks": leaks,
        "leak_checks": leak_checks,
        "gate_disagreements_app_vs_protocol": disagreements,
        "indexing_seconds": round(index_seconds, 1),
        "median_ask_seconds_without_a_model": round(sorted(latencies)[len(latencies) // 2], 3),
        "wrongly_refused": wrongly_refused,
        "unanswerable_skipped_by_floor": skipped_unanswerable,
    }
    (HERE / "results.json").write_text(json.dumps(results, indent=1) + "\n")
    print(json.dumps(results, indent=1))
    for workspace in workspaces:
        await workspace["client"].aclose()


def main() -> None:
    command_name = sys.argv[1] if len(sys.argv) == 2 else ""
    if command_name == "check":
        check_eval_unchanged()
        dataset.check([HERE / "eval.txt", HERE / "calibration.txt"], {"eval.txt": MIN_CHUNKS})
    elif command_name == "calibrate":
        prepare_database()
        asyncio.run(calibrate())
    elif command_name == "freeze":
        check_eval_unchanged()
        MANIFEST.write_text(manifest())
        print("manifest sha256:", hashlib.sha256(MANIFEST.read_bytes()).hexdigest())
    elif command_name == "run":
        check_eval_unchanged()
        if not MANIFEST.is_file() or MANIFEST.read_text() != manifest():
            raise SystemExit("The files differ from FROZEN.sha256 (or it is missing): not running.")
        if (HERE / "results.json").exists():
            raise SystemExit("results.json exists: the frozen set is run once.")
        prepare_database()
        asyncio.run(evaluate())
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
