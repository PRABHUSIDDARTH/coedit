"""Eval 2 (PROTOCOL.md).

    uv run python -m rag_eval.run check       # data checks, no model
    uv run python -m rag_eval.run calibrate   # choose the rule on calibration.txt
    uv run python -m rag_eval.run freeze      # write FROZEN.sha256
    uv run python -m rag_eval.run run         # refuses unless the frozen files are unchanged

calibrate and run need RAG_EMBED_DIR and RAG_EVAL_DATABASE_URL (a database on a throwaway
server whose name ends in _eval; it is created, migrated and filled with made-up users).

No language model is used: a script quotes the retrieved sentence nearest to the question, so
every refusal in `run` comes from the rule, and citation accuracy says nothing about how a
model would cite.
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
#: the first eval's rule, scored for comparison only
EVAL1_RULE = ("A", {"t": 0.34})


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
    """The scripted answerer: quotes the given sentence nearest to the question."""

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
        vectors = self.embedder.embed([question] + [s for _, s in candidates])
        scores = [sum(a * b for a, b in zip(vectors[0], v, strict=True)) for v in vectors[1:]]
        label, sentence = candidates[scores.index(max(scores))]
        reply = {
            "found": True,
            "answer": sentence,
            "citations": [{"source": label, "quote": sentence}],
        }
        return Completion(json.dumps(reply), 0, 0, self.model)


def embedder_from_env():
    from app.rag.onnx_embedder import OnnxEmbedder

    return OnnxEmbedder(os.environ["RAG_EMBED_DIR"])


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

    (vector,) = embedder.embed([question])
    async with SessionLocal() as db:
        return await retrieve(db, user_id, workspace["workspace_id"], question, vector, embedder, k)


def items(spec: dict) -> list[tuple[str, dict | None, str]]:
    """(question, gold or None, "answerable" | "near" | "unrelated")"""
    out = [(a["q"], a, "answerable") for a in spec["answerable"]]
    return out + [(q, None, kind) for kind in ("near", "unrelated") for q in spec[kind]]


async def features(workspace: dict, question: str, answerable: bool, name: str, embedder):
    from app.rag.answer import TOP_K

    hits = await search(workspace, workspace["user_id"], question, embedder, TOP_K)
    signals = tuple(
        (round(h.similarity, 6), round(h.lexical, 6), round(h.coverage, 6)) for h in hits
    )
    return rules.Question(name, answerable, signals)


async def calibrate() -> None:
    embedder = embedder_from_env()
    workspaces = await build(dataset.parse(HERE / "calibration.txt"), embedder)
    questions = []
    for workspace in workspaces:
        name = workspace["spec"]["name"]
        for question, gold, _ in items(workspace["spec"]):
            questions.append(await features(workspace, question, gold is not None, name, embedder))
        await workspace["client"].aclose()
    chosen = rules.select(questions)
    best = {}
    for family in rules.FAMILIES:
        params = rules.fit(family, questions)
        wrong, refused, answerable, unanswerable = rules.counts(family, params, questions)
        best[family] = {
            "params": params,
            "wrong_refusals": wrong,
            "answerable": answerable,
            "unanswerable_refused": refused,
            "unanswerable": unanswerable,
        }
    result = {
        "embedder": embedder.id,
        "calibration_sha256": hashlib.sha256((HERE / "calibration.txt").read_bytes()).hexdigest(),
        "questions": len(questions),
        "chosen": {"family": chosen["family"], "params": chosen["params"]},
        "held_out": chosen["held_out"],
        "fitted_on_all": best,
        "tradeoff_fitted_on_all": {f: rules.tradeoff(f, questions) for f in rules.FAMILIES},
    }
    (HERE / "calibration_result.json").write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(result, indent=1))


def share(successes: int, total: int) -> dict:
    low, high = rules.wilson(successes, total)
    return {
        "count": successes,
        "of": total,
        "share": round(successes / total, 3) if total else None,
        "wilson95": [round(low, 3), round(high, 3)],
    }


def gate_only(family: str, params: dict, rows: list[tuple[str, rules.Question]]) -> dict:
    wrong, refused, answerable, unanswerable = rules.counts(family, params, [q for _, q in rows])
    near = [q for kind, q in rows if kind == "near"]
    return {
        "rule": {"family": family, "params": params},
        "wrong_refusals": share(wrong, answerable),
        "unanswerable_refused": share(refused, unanswerable),
        "unanswerable_refused_near": share(rules.counts(family, params, near)[1], len(near)),
    }


async def evaluate() -> None:
    from app.rag.answer import TOP_K
    from app.ratelimit import limiter

    embedder = embedder_from_env()
    calibration = json.loads((HERE / "calibration_result.json").read_text())
    chosen = (calibration["chosen"]["family"], calibration["chosen"]["params"])
    specs = dataset.parse(HERE / "eval.txt")
    started = time.perf_counter()
    workspaces = await build(specs, embedder)
    index_seconds = time.perf_counter() - started
    sizes = [sum(len(dataset.chunks_of(f)) for f in s["files"]) for s in specs]

    rows: list[tuple[str, rules.Question]] = []
    ranks: list[int | None] = []
    chance = dict.fromkeys(KS, 0.0)
    cited_right = answered = wrong_refusals = 0
    refused = {"near": [0, 0], "unrelated": [0, 0]}
    reasons: dict[str, int] = {}
    leaks = leak_checks = disagreements = 0
    latencies: list[float] = []
    wrongly_refused, wrongly_let_through = [], []
    for workspace, size in zip(workspaces, sizes, strict=True):
        spec = workspace["spec"]
        for question, gold, kind in items(spec):
            hits = await search(workspace, workspace["user_id"], question, embedder, MRR_DEPTH)
            leaks += sum(str(h.file_id) not in workspace["files"] for h in hits)
            leak_checks += 1
            for other in workspaces:
                if other is not workspace:
                    leaks += len(
                        await search(workspace, other["user_id"], question, embedder, MRR_DEPTH)
                    )
                    leak_checks += 1
            row = await features(workspace, question, gold is not None, spec["name"], embedder)
            rows.append((kind, row))

            limiter.clear()
            asked = time.perf_counter()
            response = await workspace["client"].post(
                f"/api/workspaces/{workspace['workspace_id']}/ask", json={"question": question}
            )
            latencies.append(time.perf_counter() - asked)
            response.raise_for_status()
            body = response.json()
            leaks += sum(c["file_id"] not in workspace["files"] for c in body["citations"])
            if not body["found"]:
                reasons[body["reason"]] = reasons.get(body["reason"], 0) + 1
            # the app's gate and the protocol's rule must say the same
            disagreements += rules.decide(*chosen, row.chunks) != (
                body["reason"] != "weak_evidence"
            )

            if gold is None:
                refused[kind][0] += not body["found"]
                refused[kind][1] += 1
                if body["found"]:
                    wrongly_let_through.append(question)
                continue

            def right(file_name: str, content: str, gold=gold) -> bool:
                return file_name == gold["file"] and dataset.is_gold(content, gold["gold"])

            rank = next((n for n, h in enumerate(hits, 1) if right(h.file_name, h.content)), None)
            ranks.append(rank)
            for k in KS:
                chance[k] += min(k, size) / size
            if not body["found"]:
                wrong_refusals += 1
                wrongly_refused.append(question)
                continue
            answered += 1
            gold_ids = {str(h.chunk_id) for h in hits if right(h.file_name, h.content)}
            cited_right += bool({c["chunk_id"] for c in body["citations"]} & gold_ids)

    # secondary: the same questions with every eval document in one workspace
    merged_spec = {
        "name": "All eval documents",
        "files": [f for s in specs for f in s["files"]],
    }
    (merged,) = await build([merged_spec], embedder)
    merged_rows = []
    for spec in specs:
        for question, gold, kind in items(spec):
            row = await features(merged, question, gold is not None, spec["name"], embedder)
            merged_rows.append((kind, row))

    answerable = len(ranks)
    unanswerable = refused["near"][1] + refused["unrelated"][1]
    fitted_a = calibration["fitted_on_all"]["A"]["params"]
    results = {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "manifest_sha256": hashlib.sha256(MANIFEST.read_bytes()).hexdigest(),
        "embedder": embedder.id,
        "rule": {"family": chosen[0], "params": chosen[1]},
        "sources_per_answer": TOP_K,
        "workspaces": len(specs),
        "chunks_per_workspace": sizes,
        "wrong_refusals": share(wrong_refusals, answerable),
        "unanswerable_refused": share(refused["near"][0] + refused["unrelated"][0], unanswerable),
        "unanswerable_refused_near": share(*refused["near"]),
        "unanswerable_refused_unrelated": share(*refused["unrelated"]),
        "refusal_reasons": reasons,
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
        "secondary_gate_only": {
            "chosen_rule": gate_only(*chosen, rows),
            "cosine_only_fitted_on_calibration": gate_only("A", fitted_a, rows),
            "eval1_rule_cosine_0_34": gate_only(*EVAL1_RULE, rows),
            "merged_workspace": {
                "chunks": sum(sizes),
                "chosen_rule": gate_only(*chosen, merged_rows),
                "cosine_only_fitted_on_calibration": gate_only("A", fitted_a, merged_rows),
            },
        },
        "indexing_seconds": round(index_seconds, 1),
        "median_ask_seconds_without_a_model": round(sorted(latencies)[len(latencies) // 2], 3),
        "wrongly_refused": wrongly_refused,
        "unanswerable_let_through": wrongly_let_through,
    }
    (HERE / "results.json").write_text(json.dumps(results, indent=1) + "\n")
    print(json.dumps(results, indent=1))
    for workspace in [*workspaces, merged]:
        await workspace["client"].aclose()


def main() -> None:
    command_name = sys.argv[1] if len(sys.argv) == 2 else ""
    if command_name == "check":
        check_eval_unchanged()
        dataset.check([HERE / "eval.txt", HERE / "calibration.txt"])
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
