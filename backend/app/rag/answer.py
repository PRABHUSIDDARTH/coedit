"""A cited answer or a refusal. Retrieved text is untrusted (OWASP LLM01, LLM08): the system
prompt is constant, sources are wrapped in the user turn, the model has no tools, and its reply
is accepted only in one shape, with citations that point at sources it was given and quote
words that are really in them.

That check ties an answer to real text the user can read. It does not prove the text supports
the answer: a model that obeys an injected instruction can still write a wrong answer and
attach a real quote to it."""

import json
import re
from dataclasses import dataclass

from app.council import prompts
from app.council.model_text import sanitise
from app.rag.retrieve import Hit

NOT_FOUND = "not found in this workspace"
TOP_K = 6
MAX_REPLY = 20_000
MAX_ANSWER = 2_000
MAX_CITATIONS = 12
MIN_QUOTE = 8
_URL = re.compile(r"(?:https?:|ftp:|data:|mailto:|www\.)[^\s)\]>\"']*", re.IGNORECASE)


@dataclass(frozen=True)
class Citation:
    hit: Hit
    quote: str


@dataclass(frozen=True)
class Parsed:
    answer: str
    citations: list[Citation]


def weak_evidence(hits: list[Hit], min_similarity: float) -> bool:
    """Checked before any model call, with a deliberately low floor: true only when nothing
    retrieved is close to the question. Anything else goes to the model, which decides whether
    the text answers it and may abstain."""
    return not hits or max(h.similarity for h in hits) < min_similarity


def user_prompt(question: str, hits: list[Hit]) -> str:
    return prompts.rag_user(
        question, [f"file: {h.file_name} ({h.locator})\n{h.content}" for h in hits]
    )


def _flat(text: str) -> str:
    return " ".join(text.split()).casefold()


def _unique(pairs: list[tuple[str, object]]) -> dict:
    if len({k for k, _ in pairs}) != len(pairs):
        raise ValueError("duplicate key")
    return dict(pairs)


def parse_reply(reply: str, hits: list[Hit]) -> Parsed | str:
    """The accepted answer, or why there is none: "model_said_not_found" or "uncited"."""
    if len(reply) > MAX_REPLY:
        return "uncited"
    try:
        data = json.loads(prompts._strip_outer_fence(reply).strip(), object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        return "uncited"
    if not isinstance(data, dict):
        return "uncited"
    if data.get("found") is False:
        return "model_said_not_found"
    answer, listed = data.get("answer"), data.get("citations")
    if data.get("found") is not True or not isinstance(answer, str):
        return "uncited"
    if not isinstance(listed, list) or len(listed) > MAX_CITATIONS:
        return "uncited"
    answer = sanitise(answer).strip()
    sources = {f"S{number}": hit for number, hit in enumerate(hits, start=1)}
    citations: list[Citation] = []
    for item in listed:
        if not isinstance(item, dict):
            continue
        name, quote = item.get("source"), item.get("quote")
        if not (isinstance(name, str) and isinstance(quote, str) and name in sources):
            continue
        flat, content = _flat(quote), _flat(sources[name].content)
        if flat and flat in content and (len(flat) >= MIN_QUOTE or flat == content):
            citation = Citation(sources[name], quote.strip())
            if citation not in citations:
                citations.append(citation)
    if not citations or not answer or len(answer) > MAX_ANSWER:
        return "uncited"
    cited_text = " ".join(c.hit.content for c in citations)
    if any(url not in cited_text for url in _URL.findall(answer)):
        return "uncited"  # a link the sources do not have, e.g. one that would carry data out
    return Parsed(answer, citations)
