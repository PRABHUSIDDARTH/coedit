"""Check what the council returns for the two survey stages, and label exported files.

Both stages answer with `=== FILE: name ===` blocks, like the synthesis stage. A code fence around
a whole block is removed. The OpenAPI check is a BASIC structural one (version, info, paths,
operations, request bodies for writing methods, response schemas that $ref existing
components, local $ref targets), not full validation against the OpenAPI schema.
"""

import difflib
import json
import re
from dataclasses import dataclass, field

import yaml

from app.council import prompts
from app.council.survey import LABEL

MAX_FILE_CHARS = 200_000
# shorter quotes appear by accident, so they show nothing
MIN_AFTER_QUOTE = 12
MIN_BEFORE_QUOTE = 8
MIN_HEADINGS = 3
MAX_SCHEMAS = 10
_SCHEMA_NAME = re.compile(r"schemas/[a-z0-9][a-z0-9_.-]{0,60}\.schema\.json")
_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
_BODY_METHODS = ("post", "put", "patch")
_COMPONENT_SCHEMA = "#/components/schemas/"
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
    changes: list[dict]  # verified: real findings and quotes that code could check
    rejected: list[dict] = field(default_factory=list)  # claims that could not be verified


def _flat(text: str) -> str:
    return " ".join(text.split())


def _verify(item: dict, known_ids: set[str], original: str, revised: str) -> tuple[dict, str]:
    """(the claim as stored, why it cannot be verified or ""). No model is asked: the quotes
    are looked up as text, with runs of whitespace treated as one space. The new wording must
    really be new, and wording said to be replaced must really be gone."""
    cited = item.get("finding_ids")
    cited = [str(c) for c in cited] if isinstance(cited, list) else []
    before, after = item.get("plan_before_quote"), item.get("plan_after_quote")
    if isinstance(before, str) and before.strip().lower() in ("", "null"):
        before = None
    entry = {
        "change": str(item["change"])[:600],
        "why": str(item.get("why") or "")[:600],
        "finding_ids": [c for c in cited if c in known_ids],
        "plan_before_quote": None if before is None else str(before)[:600],
        "plan_after_quote": None if after is None else str(after)[:600],
    }
    if unknown := [c[:20] for c in cited if c not in known_ids]:
        entry["unknown_findings"] = unknown
    old, new = _flat(original), _flat(revised)
    if not entry["finding_ids"]:
        return entry, "no_citable_finding"
    if not isinstance(after, str) or len(_flat(after)) < MIN_AFTER_QUOTE:
        return entry, "no_after_quote"
    if _flat(after) not in new:
        return entry, "after_not_in_revised_plan"
    if before is not None:
        if not isinstance(before, str) or len(_flat(before)) < MIN_BEFORE_QUOTE:
            return entry, "before_not_in_original_plan"
        if _flat(before) not in old:
            return entry, "before_not_in_original_plan"
    if _flat(after) in old:
        return entry, "after_already_in_original_plan"
    if before is not None and _flat(before) in new:
        return entry, "before_still_in_revised_plan"
    return entry, ""


def parse_revision(text: str, known_ids: set[str], original: str) -> Revision:
    blocks = split_blocks(text)
    plan = blocks.get("revised_plan.md", "").strip()
    if not plan:
        raise UnusableOutput("revised_plan.md is missing or empty")
    if "changes.json" not in blocks:
        raise UnusableOutput("changes.json is missing")
    try:
        listed = json.loads(blocks["changes.json"].strip())
    except (ValueError, RecursionError):
        raise UnusableOutput("changes.json is not valid JSON") from None
    if not isinstance(listed, list):
        raise UnusableOutput("changes.json must be a list")
    changes, rejected = [], []
    for item in listed[:100]:
        if not isinstance(item, dict) or not str(item.get("change") or "").strip():
            rejected.append({"change": str(item)[:600], "unverified_reason": "not_a_change"})
            continue
        entry, why_not = _verify(item, known_ids, original, plan)
        if why_not:
            rejected.append(entry | {"unverified_reason": why_not})
        else:
            changes.append(entry)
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


def _lookup(document: dict, ref: str) -> tuple[bool, object]:
    node: object = document
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, dict) or part not in node:
            return False, None
        node = node[part]
    return True, node


def _followed(document: dict, node: object) -> object:
    """A request body or response object, following its own $ref into components."""
    for _ in range(5):
        if not (isinstance(node, dict) and isinstance(node.get("$ref"), str)):
            break
        node = _lookup(document, node["$ref"])[1] if node["$ref"].startswith("#/") else None
    return node


def _media_schemas(node: object) -> list[object]:
    """The schema of each media type of a request body or response; None where one is missing."""
    content = node.get("content") if isinstance(node, dict) else None
    if not isinstance(content, dict):
        return []
    return [m.get("schema") if isinstance(m, dict) else None for m in content.values()]


def _check_operation(document: dict, method: str, operation: object) -> list[str]:
    operation = operation if isinstance(operation, dict) else {}
    problems = []
    if method in _BODY_METHODS:
        schemas = _media_schemas(_followed(document, operation.get("requestBody")))
        if not schemas or not all(isinstance(s, dict) and s for s in schemas):
            problems.append("a POST, PUT or PATCH operation has no request body schema")
    responses = operation.get("responses")
    if not (isinstance(responses, dict) and responses):
        return problems + ["an operation has no responses"]
    answered = False
    for code, raw in responses.items():
        response = _followed(document, raw)
        has_content = isinstance(response, dict) and "content" in response
        schemas = _media_schemas(response)
        if has_content and (not schemas or not all(isinstance(s, dict) and s for s in schemas)):
            problems.append("a response with content has no schema")
            continue
        for schema in schemas:
            if not any(r.startswith(_COMPONENT_SCHEMA) for r in _refs(schema)):
                problems.append("a response schema does not $ref a component schema")
        success = str(code).upper().startswith("2")
        answered = answered or (success and (str(code) == "204" or bool(schemas)))
    if not answered:
        problems.append("an operation has no 2xx response with a schema (or a 204)")
    return problems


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
        for method, operation in operations.items():
            problems += _check_operation(doc, method, operation)
    for ref in _refs(doc):
        if not ref.startswith("#/"):
            problems.append("an external $ref is not allowed")
        elif not _lookup(doc, ref)[0]:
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


# ---------------------------------------------------------------- architecture

# only a path that follows a method name is read as an endpoint: "/var/data" is not one
_ENDPOINT = re.compile(
    r"(?<![A-Za-z])(GET|PUT|POST|DELETE|OPTIONS|HEAD|PATCH|TRACE)(?![A-Za-z])"
    r"[\s`*:|]+(/[A-Za-z0-9_./{}:~-]*)"
)


def _path_key(path: str) -> str:
    """One spelling for /a/{id}, /a/:id and /a/{toolId}/ ."""
    parts = path.rstrip(".:/").split("/")
    return "/".join("{}" if p.startswith(":") or "{" in p else p for p in parts) or "/"


def openapi_endpoints(openapi_text: str) -> list[str]:
    """["GET /path", ...] from an OpenAPI file that has passed check_openapi."""
    paths = yaml.safe_load(openapi_text)["paths"]
    return [f"{m.upper()} {path}" for path, item in paths.items() for m in _METHODS if m in item]


def named_endpoints(text: str) -> list[tuple[str, str]]:
    return [(m[1], m[2].rstrip(".:")) for m in _ENDPOINT.finditer(text)]


def headings(markdown: str) -> list[str]:
    out, fenced = [], False
    for line in markdown.splitlines():
        if prompts._FENCE_LINE.match(line):
            fenced = not fenced
        elif not fenced and re.match(r"#{1,6}\s+\S", line):
            out.append(line.strip())
    return out


def architecture_text(reply: str) -> str:
    """The file in a reply to the architecture stage, with or without a marker or fence."""
    blocks = split_blocks(reply)
    text = blocks.get("ARCHITECTURE.md") or prompts._strip_outer_fence(reply)
    return text.strip() + "\n"


def check_architecture(text: str, openapi_text: str) -> list[str]:
    if len(text) > MAX_FILE_CHARS:
        return ["too large"]
    problems = []
    if len(headings(text)) < MIN_HEADINGS:
        problems.append(f"fewer than {MIN_HEADINGS} headings")
    allowed: dict[str, set[str]] = {}
    for endpoint in openapi_endpoints(openapi_text):
        method, path = endpoint.split(" ", 1)
        allowed.setdefault(_path_key(path), set()).add(method)
    unknown = sorted(
        {f"{m} {p}" for m, p in named_endpoints(text) if m not in allowed.get(_path_key(p), ())}
    )
    problems += [f"names an endpoint the contract does not have: {e[:100]}" for e in unknown[:10]]
    if len(unknown) > 10:
        problems.append(f"and {len(unknown) - 10} more such endpoints")
    return problems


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
