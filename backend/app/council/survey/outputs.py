"""Check what the council returns for the two survey stages, and label exported files.

Both stages answer with `=== FILE: name ===` blocks, like the synthesis stage. A code fence around
a whole block is removed. The OpenAPI check is a BASIC structural one (version, info, paths,
operations, responses, local $ref targets), not full validation against the OpenAPI schema.
"""

import difflib
import json
import re
from dataclasses import dataclass, field

import yaml

from app.council import prompts
from app.council.survey import LABEL

MAX_FILE_CHARS = 200_000
MAX_SCHEMAS = 10
_SCHEMA_NAME = re.compile(r"schemas/[a-z0-9][a-z0-9_.-]{0,60}\.schema\.json")
_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
_JSON_TYPES = {"object", "array", "string", "number", "integer", "boolean", "null"}
_SCHEMA_WORDS = ("type", "properties", "$ref", "oneOf", "anyOf", "allOf", "$defs", "enum", "items")


class UnusableOutput(Exception):
    """The message is a fixed reason, safe to show: it never quotes the model's text."""


def split_blocks(text: str) -> dict[str, str]:
    text = prompts._strip_outer_fence(text)
    markers = list(prompts._MARKER.finditer(text))
    blocks = {}
    for i, marker in enumerate(markers):
        end = markers[i + 1].start() if i + 1 < len(markers) else len(text)
        body = text[marker.end() : end].strip("\n")
        body = prompts._drop_stray_closing_fence(prompts._strip_outer_fence(body))
        blocks[marker.group(1).strip()] = body.strip("\n") + "\n"
    return blocks


# ---------------------------------------------------------------- plan revision


@dataclass(frozen=True)
class Revision:
    plan: str
    changes: list[dict]  # every one cites at least one existing finding
    rejected: list[dict] = field(default_factory=list)  # cited no existing finding


def parse_revision(text: str, known_ids: set[str]) -> Revision:
    blocks = split_blocks(text)
    plan = blocks.get("revised_plan.md", "").strip()
    if not plan:
        raise UnusableOutput("revised_plan.md is missing or empty")
    if "changes.json" not in blocks:
        raise UnusableOutput("changes.json is missing")
    try:
        listed = json.loads(blocks["changes.json"].strip())
    except ValueError:
        raise UnusableOutput("changes.json is not valid JSON") from None
    if not isinstance(listed, list):
        raise UnusableOutput("changes.json must be a list")
    changes, rejected = [], []
    for item in listed[:100]:
        if not isinstance(item, dict) or not str(item.get("change") or "").strip():
            continue
        cited = item.get("findings")
        cited = [str(c) for c in cited] if isinstance(cited, list) else []
        entry = {
            "change": str(item["change"])[:600],
            "why": str(item.get("why") or "")[:600],
            "findings": [c for c in cited if c in known_ids],
        }
        unknown = [c[:20] for c in cited if c not in known_ids]
        if unknown:
            entry["unknown_findings"] = unknown
        (changes if entry["findings"] else rejected).append(entry)
    if not changes:
        raise UnusableOutput("no change cites a real finding")
    return Revision(plan, changes, rejected)


def plan_diff(before: str, after: str) -> list[dict[str, str]]:
    """Line diff for the before/after view."""
    a, b = before.strip().splitlines(), after.strip().splitlines()
    out: list[dict[str, str]] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if tag == "equal":
            out += [{"op": "same", "text": line} for line in a[i1:i2]]
            continue
        out += [{"op": "del", "text": line} for line in a[i1:i2]]
        out += [{"op": "add", "text": line} for line in b[j1:j2]]
    return out


# ---------------------------------------------------------------- contracts


def _refs(node: object, depth: int = 0) -> list[str]:
    if depth > 60:
        return []
    if isinstance(node, dict):
        own = [node["$ref"]] if isinstance(node.get("$ref"), str) else []
        return own + [r for v in node.values() for r in _refs(v, depth + 1)]
    if isinstance(node, list):
        return [r for v in node for r in _refs(v, depth + 1)]
    return []


def _resolves(document: dict, ref: str) -> bool:
    node: object = document
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, dict) or part not in node:
            return False
        node = node[part]
    return True


def check_openapi(text: str) -> list[str]:
    if len(text) > MAX_FILE_CHARS:
        return ["too large"]
    try:
        doc = yaml.safe_load(text)
    except (yaml.YAMLError, ValueError, RecursionError):
        return ["not valid YAML"]
    if not isinstance(doc, dict):
        return ["not a mapping"]
    problems = []
    if not str(doc.get("openapi") or "").startswith("3."):
        problems.append("openapi must be a 3.x version")
    info = doc.get("info")
    if not (isinstance(info, dict) and info.get("title") and info.get("version")):
        problems.append("info needs a title and a version")
    paths = doc.get("paths")
    if not (isinstance(paths, dict) and paths):
        return problems + ["paths must be a non-empty mapping"]
    for path, item in paths.items():
        if not str(path).startswith("/"):
            problems.append("a path must start with /")
        operations = {m: item[m] for m in _METHODS if m in item} if isinstance(item, dict) else {}
        if not operations:
            problems.append("a path has no operation")
        for operation in operations.values():
            responses = operation.get("responses") if isinstance(operation, dict) else None
            if not (isinstance(responses, dict) and responses):
                problems.append("an operation has no responses")
    for ref in _refs(doc):
        if not ref.startswith("#/"):
            problems.append("an external $ref is not allowed")
        elif not _resolves(doc, ref):
            problems.append("a $ref is unresolved")
    return sorted(set(problems))


def check_json_schema(text: str) -> list[str]:
    if len(text) > MAX_FILE_CHARS:
        return ["too large"]
    try:
        schema = json.loads(text)
    except (ValueError, RecursionError):
        return ["not valid JSON"]
    if not isinstance(schema, dict):
        return ["not a JSON object"]
    problems = []
    if not any(word in schema for word in _SCHEMA_WORDS):
        problems.append("describes nothing (no type, properties, $ref or similar)")
    kinds = schema.get("type")
    if kinds is not None:
        listed = kinds if isinstance(kinds, list) else [kinds]
        if not all(isinstance(k, str) and k in _JSON_TYPES for k in listed):
            problems.append("type is not a JSON Schema type")
    if "properties" in schema and not isinstance(schema["properties"], dict):
        problems.append("properties must be an object")
    required = schema.get("required", [])
    if not (isinstance(required, list) and all(isinstance(r, str) for r in required)):
        problems.append("required must be a list of names")
    return problems


@dataclass(frozen=True)
class Contracts:
    files: dict[str, str]  # only files that passed their check
    problems: dict[str, list[str]]  # by file name; "schemas/" = no schema at all

    @property
    def ok(self) -> bool:
        return not self.problems


def parse_contracts(text: str) -> Contracts:
    blocks = split_blocks(text)
    files: dict[str, str] = {}
    problems: dict[str, list[str]] = {}
    schemas = [n for n in blocks if _SCHEMA_NAME.fullmatch(n)][:MAX_SCHEMAS]
    for name in (["openapi.yaml"] if "openapi.yaml" in blocks else []) + schemas:
        check = check_openapi if name == "openapi.yaml" else check_json_schema
        if found := check(blocks[name]):
            problems[name] = found
        else:
            files[name] = blocks[name]
    if "openapi.yaml" not in blocks:
        problems["openapi.yaml"] = ["missing"]
    if not schemas:
        problems["schemas/"] = ["no data or event JSON Schema was given"]
    return Contracts(files, problems)


# ---------------------------------------------------------------- exports


def labelled(name: str, content: str) -> str:
    """`content` with LABEL added in a way that keeps the file valid."""
    if name.endswith((".yaml", ".yml")):
        return f"# {LABEL}\n{content}"
    if name.endswith(".json"):
        data = json.loads(content)
        if not isinstance(data, dict):
            data = {"items": data}
        old = data.pop("$comment", None)
        comment = f"{LABEL} | {old}" if old else LABEL
        return json.dumps({"$comment": comment, **data}, indent=2, ensure_ascii=False) + "\n"
    return f"> {LABEL}\n\n{content}"
