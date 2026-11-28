"""Check what the council returns for the survey stages, and label exported files.

The revision stage replies with a JSON patch list and the contracts stage with one JSON object,
from which THIS code writes openapi.yaml and the schema files. The OpenAPI check is a BASIC structural one (version, info, paths,
operations, request bodies for writing methods, response schemas that $ref existing
components, local $ref targets), not full validation against the OpenAPI schema.
"""

import difflib
import json
import re
from collections import Counter
from dataclasses import dataclass, field

import yaml

from app.config import get_settings
from app.council import prompts
from app.council.survey import LABEL

MAX_FILE_CHARS = 200_000
MIN_HEADINGS = 3
_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
_BODY_METHODS = ("post", "put", "patch")
_COMPONENT_SCHEMA = "#/components/schemas/"
_JSON_TYPES = {"object", "array", "string", "number", "integer", "boolean", "null"}
_SCHEMA_WORDS = ("type", "properties", "$ref", "oneOf", "anyOf", "allOf", "$defs", "enum", "items")


class UnusableOutput(Exception):
    """The message is a fixed reason, safe to show: it never quotes the model's text."""


class DuplicateKey(yaml.YAMLError):
    """The same mapping key twice. The usual loaders silently keep only the last one."""

    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.key = key[:80]


class _StrictLoader(yaml.SafeLoader):
    """SafeLoader that refuses a duplicate mapping key at any depth. Keys are compared as text,
    so 200 and "200" are one status code. Merge keys (<<) may override, as YAML intends."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict:
        seen: set[str] = set()
        for key_node, _ in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                continue
            key = str(self.construct_object(key_node, deep=True))
            if key in seen:
                raise DuplicateKey(key)
            seen.add(key)
        return super().construct_mapping(node, deep)


def load_yaml(text: str) -> object:
    return yaml.load(text, Loader=_StrictLoader)  # noqa: S506 - a SafeLoader subclass


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    out: dict = {}
    for key, value in pairs:
        if key in out:
            raise DuplicateKey(key)
        out[key] = value
    return out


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
#
# The council does not rewrite the plan. It proposes patches; this code applies the usable ones
# to the ORIGINAL plan, so the revised plan holds nothing that no patch put there.

OPS = ("replace", "insert_after", "delete")

# ---------------------------------------------------------------- sentences

_ABBREVIATIONS = ("e.g.", "i.e.", "etc.", "vs.", "cf.")
_MARKER_AT = re.compile(r"(?:[-*+]|\d{1,3}[.)]|#{1,6}|>)[ \t]+")
# a sentence end inside a line: the mark, any closing quote or bracket, space, then a capital
# or digit (perhaps after an opening quote or bracket)
_INNER_END = re.compile(r"[.!?][\"')\]]*(?=[ \t]+[\"'(\[]*[A-Z0-9])")
_ENDS_SENTENCE = re.compile(r"[.!?][\"')\]]*$")


def _skip_markers(text: str, at: int) -> int:
    while match := _MARKER_AT.match(text, at):
        at = match.end()
    return at


def _sentence_spans(text: str) -> list[tuple[int, int, int]]:
    """(line-level start, start after any list or heading marker, end) of every sentence.
    A new line starts a new unit when the line above ends a sentence, or the new one begins
    with a capital, a digit or a marker; otherwise it continues a wrapped sentence. A blank
    line always ends one. "Dr. Smith" is split; "e.g. x" is not."""
    units: list[tuple[int, int]] = []
    open_at: int | None = None
    previous_end = 0
    for line in re.finditer(r"(?m)^.*$", text):  # one match per line, blank ones too
        stripped = line[0].strip()
        if not stripped:
            if open_at is not None:
                units.append((open_at, previous_end))
                open_at = None
            continue
        first = line.start() + len(line[0]) - len(line[0].lstrip())
        fresh = (
            open_at is None
            or _ENDS_SENTENCE.search(text[open_at:previous_end])
            or _MARKER_AT.match(text, first)
            or re.match(r"[\"'(\[]*[A-Z0-9]", stripped)
        )
        if fresh:
            if open_at is not None:
                units.append((open_at, previous_end))
            open_at = first
        previous_end = line.start() + len(line[0].rstrip())
    if open_at is not None:
        units.append((open_at, previous_end))

    spans = []
    for start, end in units:
        begin = start
        for match in _INNER_END.finditer(text, start, end):
            so_far = text[_skip_markers(text, begin) : match.end()]
            if so_far.endswith(_ABBREVIATIONS) or not so_far.rstrip(".)"):
                continue
            if _MARKER_AT.fullmatch(text[begin : match.end()] + " "):  # "1." of a list
                continue
            spans.append((begin, _skip_markers(text, begin), match.end()))
            begin = (
                match.end() + len(text[match.end() : end]) - len(text[match.end() : end].lstrip())
            )
        if begin < end:
            spans.append((begin, _skip_markers(text, begin), end))
    return spans


def sentences(text: str) -> list[str]:
    return [text[inner:end] for _, inner, end in _sentence_spans(text)]


def _whole_sentences(new: str) -> bool:
    """New text must be complete sentences: it starts like one and ends with . ! or ?"""
    body = new.strip()
    body = body[_skip_markers(body, 0) :]
    return bool(re.match(r"[\"'(\[]*[A-Z0-9]", body)) and bool(_ENDS_SENTENCE.search(body))


# ---------------------------------------------------------------- repeats

#: new text this close to a sentence the plan already has is refused
NEAR_DUPLICATE = 0.8
# words, plus the signs that carry meaning: "5%" is not "5", "$5" is not a euro price
_WORD = re.compile(r"\w+|[%$\u20ac\u00a3\u00a5+<>=]")


def _words(text: str) -> list[str]:
    """`text` without case, spacing or punctuation."""
    return _WORD.findall(text.casefold())


def similarity(existing: str, new: str) -> float:
    """difflib ratio over the two lists of words: 2 x matching words / all words, in order."""
    return difflib.SequenceMatcher(a=_words(existing), b=_words(new), autojunk=False).ratio()


def _near_duplicate(new: str, others: list[str]) -> dict | None:
    """The first sentence of `new` that nearly repeats one of `others`, as a reason's detail."""
    for sentence in sentences(new.strip()):
        for other in others:
            if (score := similarity(other, sentence)) >= NEAR_DUPLICATE:
                return {"similar_to": other[:600], "similarity": round(score, 2)}
    return None


def _other_sentences(original: str, op: str, span: tuple[int, int]) -> list[str]:
    """The plan's sentences, without the ones a replacement takes the place of."""
    start, end = span
    return [
        original[inner:stop]
        for line_start, inner, stop in _sentence_spans(original)
        if not (op == "replace" and stop <= end and (inner >= start or line_start >= start))
    ]


# ---------------------------------------------------------------- sanity check

_SANITY = {
    "lowercase_sentence_start": re.compile(r"[.!?][\"')\]]*\s+[a-z]"),
    "doubled_punctuation": re.compile(
        r"([,;:!?])[ \t]*\1|\.[ \t]*\.|[,;:][ \t]*[.!?]|[.!?][ \t]*[,;]"
    ),
    "doubled_space": re.compile(r"(?<=\S)[ \t]{2,}(?=\S)"),
    "empty_line": re.compile(r"(?m)^[ \t]*$"),
}


def _faults(text: str) -> Counter[str]:
    plain = text.replace("...", "\u2026")
    for short in _ABBREVIATIONS:  # their dots are not sentence ends
        plain = re.sub(re.escape(short), short.replace(".", ""), plain, flags=re.IGNORECASE)
    return Counter({name: len(p.findall(plain)) for name, p in _SANITY.items()})


def new_violations(original: str, revised: str) -> list[str]:
    """Kinds of fault the revised text has MORE of than the original. Faults the user's own
    plan already had do not count."""
    if not revised.strip():
        return ["empty_plan"]
    before, after = _faults(original), _faults(revised)
    return [name for name in _SANITY if after[name] > before[name]]


@dataclass(frozen=True)
class Revision:
    plan: str  # the original with the applied patches; equal to it when none applied
    applied: list[dict]
    rejected: list[dict] = field(default_factory=list)  # each with a "reason" code


def rejected_by_reason(rejected: list[dict]) -> dict[str, int]:
    return dict(sorted(Counter(r["reason"] for r in rejected).items()))


def _patch_list(reply: str) -> list:
    blocks = split_blocks(reply)
    text = (blocks.get("patches.json") or prompts._strip_outer_fence(reply)).strip()
    decoder = json.JSONDecoder(object_pairs_hook=_unique_object)
    if text[:1] in ("[", "{"):
        starts = [0]  # a whole value: a list found inside the wrong object does not count
    else:  # prose around the list
        starts = [m.start() for m in re.finditer(r"\[", text)][:5]
    for start in starts:
        try:
            data, _ = decoder.raw_decode(text, start)
        except (ValueError, RecursionError, DuplicateKey):
            continue
        if isinstance(data, dict):
            data = data.get("patches")
        if isinstance(data, list):
            return data
    raise UnusableOutput("the reply is not a JSON patch list")


def _matches(original: str, find: str) -> list[tuple[int, int]]:
    """Every place `find` occurs, treating any run of whitespace as any other. A match may not
    start or end inside a word. Overlapping places are all counted."""
    words = find.split()
    pattern = r"\s+".join(re.escape(w) for w in words)
    if re.match(r"\w", words[0]):
        pattern = r"(?<!\w)" + pattern
    if re.search(r"\w$", words[-1]):
        pattern += r"(?!\w)"
    return [(m.start(1), m.end(1)) for m in re.finditer(f"(?=({pattern}))", original)]


def _span(
    item: dict, original: str, citable: set[str], not_citable: dict[str, str]
) -> tuple[tuple[int, int] | None, str]:
    """(where the patch goes in the original, why it is rejected or "")."""
    op, find, new = item.get("op"), item.get("find"), item.get("text")
    if op not in OPS:
        return None, "unknown_op"
    if not isinstance(find, str) or not find.split():
        return None, "no_find"
    if op != "delete" and not (isinstance(new, str) and new.strip()):
        return None, "no_text"
    cited = item.get("finding_ids")
    if not isinstance(cited, list) or not cited:
        return None, "no_finding_ids"
    for raw in cited:  # every cited finding has to be citable
        if str(raw) not in citable:
            why = not_citable.get(str(raw))
            reasons = {
                "assigned_attribute": "assigned_attribute_finding",
                "below_threshold": "finding_below_threshold",
            }
            return None, reasons.get(why, "unknown_finding")
    found = _matches(original, find)
    if len(found) != 1:
        return None, "find_not_unique" if found else "find_not_in_plan"
    start, end = found[0]
    spans = _sentence_spans(original)
    starts = {s for line_start, inner, _ in spans for s in (line_start, inner)}
    ends = {e for _, _, e in spans if _ENDS_SENTENCE.search(original[:e])}
    if op == "insert_after":
        if end not in ends:
            return None, "insert_not_at_sentence_end"
    elif start not in starts or end not in ends:
        return None, "find_not_whole_sentences"
    if op != "delete" and not _whole_sentences(new):
        return None, "text_not_whole_sentences"
    flat = " ".join(original.split())
    if op == "replace" and _words(new) == _words(find):
        return None, "no_op"
    if op == "insert_after" and " ".join(new.split()) in flat:
        return None, "text_already_in_plan"
    return found[0], ""


def _edit(original: str, op: str, start: int, end: int, new: str) -> tuple[int, int, str]:
    """The (start, end, replacement) that carries out one patch on the original."""
    if op == "replace":
        return start, end, new.strip()
    if op == "insert_after":
        new = new.strip()
        if end == len(original) or original[end] == "\n":  # the match ends its line
            return end, end, "\n" + new
        return end, end, new if new[0] in ",.;:)!?" else " " + new
    line_start = original.rfind("\n", 0, start) + 1
    line_end = original.find("\n", end)
    line_end = len(original) if line_end < 0 else line_end
    rest = (original[line_start:start] + original[end:line_end]).strip()
    if not rest or _MARKER_AT.fullmatch(rest + " "):  # nothing but a list marker is left
        if line_end < len(original):
            return line_start, line_end + 1, ""
        return max(line_start - 1, 0), line_end, ""
    before = original[line_start:start].strip()
    if not before or _MARKER_AT.fullmatch(before + " "):  # first on the line: drop what follows
        while end < line_end and original[end] == " ":
            end += 1
        return start, end, ""
    while start > line_start and original[start - 1] == " ":  # no doubled or stranded space
        start -= 1
    return start, end, ""


def parse_patches(
    reply: str, original: str, citable: set[str], not_citable: dict[str, str]
) -> Revision:
    """Apply the usable patches of a reply to `original`. Every `find` is looked up in the
    original, so no patch can depend on another's output. A patch that overlaps an earlier one
    is rejected (two insertions after the same text are both kept, in order)."""
    applied: list[dict] = []
    added: list[str] = []  # sentences of the patches accepted so far
    rejected: list[dict] = []
    taken: list[tuple[int, int, str]] = []  # (start, end, op) of accepted matches
    edits: list[tuple[int, int, int, str]] = []
    for item in _patch_list(reply)[:100]:
        if not isinstance(item, dict):
            rejected.append({"find": str(item)[:600], "reason": "not_a_patch"})
            continue
        entry = {
            "op": str(item.get("op"))[:20],
            "find": str(item.get("find") or "")[:2000],
            "text": None if item.get("op") == "delete" else str(item.get("text") or "")[:2000],
            "finding_ids": [str(c)[:20] for c in item.get("finding_ids") or []]
            if isinstance(item.get("finding_ids"), list)
            else [],
            "rationale": str(item.get("rationale") or "")[:600],
        }
        span, reason = _span(item, original, citable, not_citable)
        if span is not None:
            start, end = span
            clash = any(
                start < e and s < end
                and not (op == item["op"] == "insert_after" and e == end)
                for s, e, op in taken
            )  # fmt: skip
            reason = "overlaps_earlier_patch" if clash else ""
        if reason:
            rejected.append(entry | {"reason": reason})
            continue
        if item["op"] != "delete":
            others = _other_sentences(original, item["op"], span) + added
            if repeat := _near_duplicate(item["text"], others):
                rejected.append(entry | {"reason": "near_duplicate", "detail": repeat})
                continue
        at, to, new = _edit(original, item["op"], *span, str(item.get("text") or ""))
        # rebuilt from the original with the accepted patches and this one, then checked
        if broken := new_violations(
            original, _rebuild(original, [*edits, (at, to, len(edits), new)])
        ):
            rejected.append(entry | {"reason": "breaks_sentences", "detail": broken})
            continue
        taken.append((*span, item["op"]))
        edits.append((at, to, len(edits), new))
        applied.append(entry)
        if item["op"] != "delete":
            added += sentences(item["text"].strip())
    return Revision(_rebuild(original, edits), applied, rejected)


def _rebuild(original: str, edits: list[tuple[int, int, int, str]]) -> str:
    """Right to left, so earlier positions stay valid; at one position later patches go
    first, which leaves them in their listed order."""
    plan = original
    for at, to, _, new in sorted(edits, reverse=True):
        plan = plan[:at] + new + plan[to:]
    return plan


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
        doc = load_yaml(text)
    except DuplicateKey as exc:
        return [f"duplicate mapping key: {exc.key}"]
    except (yaml.YAMLError, ValueError, TypeError, RecursionError):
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
        schema = json.loads(text, object_pairs_hook=_unique_object)
    except DuplicateKey as exc:
        return [f"duplicate mapping key: {exc.key}"]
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


MAX_ENDPOINTS = 50
_COMPONENT_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,60}")
_PATH = re.compile(r"/[A-Za-z0-9_./{}:~-]{0,200}")
_PATH_PARAMETER = re.compile(r"\{([A-Za-z0-9_.-]+)\}")


@dataclass(frozen=True)
class Contracts:
    files: dict[str, str]  # only files that passed their check
    problems: dict[str, list[str]]  # by file name; "schemas/" = no schema at all
    #: repeated endpoints and components that were left out (the first of each was kept)
    dropped: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def _unusable_contracts(problem: str) -> Contracts:
    return Contracts(
        {}, {"openapi.yaml": [problem], "schemas/": ["no data or event JSON Schema was given"]}
    )


def _contract_object(reply: str) -> dict | str:
    """The one JSON object of a reply (bare, fenced or with prose around it), or why not."""
    if len(reply) > MAX_FILE_CHARS:
        return "too large"
    blocks = split_blocks(reply)
    text = (next(iter(blocks.values()), None) or prompts._strip_outer_fence(reply)).strip()
    start = text.find("{")
    if start >= 0:
        try:
            data, _ = json.JSONDecoder(object_pairs_hook=_unique_object).raw_decode(text, start)
        except DuplicateKey as exc:
            return f"duplicate mapping key: {exc.key}"
        except (ValueError, RecursionError):
            pass
        else:
            if isinstance(data, dict):
                return data
    return "the reply is not a JSON object"


def _components(
    items: object, problems: set[str], dropped: list[str], limit: int
) -> dict[str, dict]:
    if not (isinstance(items, list) and items):
        problems.add("components must be a non-empty list")
        return {}
    out: dict[str, dict] = {}
    seen: set[str] = set()  # without case: two names may not share a schema file
    for item in items:
        name = item.get("name") if isinstance(item, dict) else None
        if not (
            isinstance(name, str)
            and _COMPONENT_NAME.fullmatch(name)
            and isinstance(item.get("schema"), dict)
            and item["schema"]
        ):
            problems.add("a component needs a name and a schema object")
        elif name.lower() in seen:
            dropped.append(f"schema {name}")
        else:
            seen.add(name.lower())
            out[name] = item["schema"]
    if len(out) > limit:
        problems.add(
            f"{len(out)} components; the limit is {limit} (SURVEY_CONTRACT_MAX_COMPONENTS)"
        )
    return out


def _component_ref(value: object, problems: set[str]) -> str | None:
    """The component an endpoint names, as a $ref; None when it names nothing."""
    if value is None or value == "":
        return None
    if isinstance(value, str):
        name = value.removeprefix(_COMPONENT_SCHEMA)
        if _COMPONENT_NAME.fullmatch(name):
            return _COMPONENT_SCHEMA + name
    problems.add("a request or response must name a component, or be null")
    return None


def _json_content(ref: str) -> dict:
    return {"content": {"application/json": {"schema": {"$ref": ref}}}}


def _paths(items: object, problems: set[str], dropped: list[str]) -> dict[str, dict]:
    """The OpenAPI paths. A repeated (method, path) keeps its first form; a trailing "/" does
    not make another path."""
    if not (isinstance(items, list) and items):
        problems.add("endpoints must be a non-empty list")
        return {}
    if len(items) > MAX_ENDPOINTS:
        problems.add(f"more than {MAX_ENDPOINTS} endpoints")
        return {}
    paths: dict[str, dict] = {}
    for item in items:
        if not isinstance(item, dict):
            problems.add("an endpoint is not an object")
            continue
        method, path = item.get("method"), item.get("path")
        method = method.strip().lower() if isinstance(method, str) else ""
        if method not in _METHODS:
            problems.add("an endpoint has an unknown method")
            continue
        if not (isinstance(path, str) and _PATH.fullmatch(path)):
            problems.add("an endpoint path must start with / and hold no spaces")
            continue
        path = path.rstrip("/") or "/"
        if method in paths.get(path, {}):
            dropped.append(f"{method.upper()} {path}")
            continue
        operation: dict = {}
        if isinstance(item.get("summary"), str) and item["summary"].strip():
            operation["summary"] = item["summary"].strip()[:300]
        if names := dict.fromkeys(_PATH_PARAMETER.findall(path)):
            operation["parameters"] = [
                {"name": n, "in": "path", "required": True, "schema": {"type": "string"}}
                for n in names
            ]
        request = _component_ref(item.get("request"), problems)
        if request and method in _BODY_METHODS:
            operation["requestBody"] = {"required": True} | _json_content(request)
        if answer := _component_ref(item.get("response"), problems):
            operation["responses"] = {"200": {"description": "OK"} | _json_content(answer)}
        else:
            operation["responses"] = {"204": {"description": "No content"}}
        paths.setdefault(path, {})[method] = operation
    return paths


def _standalone(node: object, depth: int = 0) -> object:
    """A component schema for its own file: references point at the other files."""
    if depth > 60:
        return {}
    if isinstance(node, dict):
        out = {k: _standalone(v, depth + 1) for k, v in node.items()}
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith(_COMPONENT_SCHEMA):
            out["$ref"] = f"{ref.removeprefix(_COMPONENT_SCHEMA).lower()}.schema.json"
        return out
    if isinstance(node, list):
        return [_standalone(v, depth + 1) for v in node]
    return node


def parse_contracts(reply: str) -> Contracts:
    """openapi.yaml and the schema files, written by this code from the model's JSON. A mapping
    cannot hold a key twice, so the YAML cannot either; it is still read back by the strict
    loader and put through the same checks as before."""
    data = _contract_object(reply)
    if isinstance(data, str):
        return _unusable_contracts(data)
    found: set[str] = set()
    dropped: list[str] = []
    limit = get_settings().survey_contract_max_components  # read now, not at import
    components = _components(data.get("components"), found, dropped, limit)
    paths = _paths(data.get("endpoints"), found, dropped)
    files: dict[str, str] = {}
    problems: dict[str, list[str]] = {}
    if not found:
        document = {
            "openapi": "3.0.3",
            "info": {"title": "API contract", "version": "0.1"},
            "paths": paths,
            "components": {"schemas": components},
        }
        try:
            # through JSON first: no object is shared, so the YAML has no anchors
            text = yaml.safe_dump(
                json.loads(json.dumps(document, allow_nan=False)),
                sort_keys=False,
                allow_unicode=True,
            )
        except (ValueError, RecursionError, yaml.YAMLError):
            found.add("the schemas cannot be written as YAML")
        else:
            found |= set(check_openapi(text))
    if found:
        problems["openapi.yaml"] = sorted(found)
        if not components:
            problems["schemas/"] = ["no data or event JSON Schema was given"]
        return checked_contract(files, problems, dropped)  # nothing is written
    files["openapi.yaml"] = text
    for name, schema in components.items():
        file = f"schemas/{name.lower()}.schema.json"
        try:
            body = json.dumps(_standalone(schema), indent=2, ensure_ascii=False, allow_nan=False)
        except (ValueError, RecursionError):
            problems[file] = ["not valid JSON"]
            continue
        if wrong := check_json_schema(body):
            problems[file] = wrong
        else:
            files[file] = body + "\n"
    return checked_contract(files, problems, dropped)


def dangling_refs(files: dict[str, str]) -> list[str]:
    """Every $ref in these contract files that does not lead somewhere inside them, as
    "file -> ref". "#/..." is looked up in the same file; in a schema file,
    "name.schema.json" (with or without "#/...") needs that file in the set. Anything else
    leads nowhere."""
    documents = {
        name: load_yaml(text) if name == "openapi.yaml" else json.loads(text)
        for name, text in files.items()
    }
    broken = set()
    for name, document in documents.items():
        for ref in _refs(document):
            file, hash_sign, pointer = ref.partition("#")
            target = document
            if file:
                target = documents.get(f"schemas/{file}") if name != "openapi.yaml" else None
            found = isinstance(target, dict) and (
                not hash_sign or (pointer.startswith("/") and _lookup(target, "#" + pointer)[0])
            )
            if not (found and (file or hash_sign)):
                broken.add(f"{name} -> {ref[:200]}")
    return sorted(broken)


def checked_contract(
    files: dict[str, str], problems: dict[str, list[str]], dropped: list[str]
) -> Contracts:
    """The last step, for the whole set: all of it is saved or none of it is. Any problem, or
    any $ref that leads nowhere, refuses every file. (Labelling a file for export later adds
    only a comment, so no reference changes.)"""
    problems = dict(problems)
    if broken := dangling_refs(files):
        shown = [f"a $ref leads to nothing in the saved files: {b}" for b in broken[:10]]
        problems["openapi.yaml"] = problems.get("openapi.yaml", []) + shown
    if not problems:
        return Contracts(files, {}, dropped)
    whole = "not saved: the whole contract was rejected"
    problems.setdefault("openapi.yaml", [whole])
    problems.setdefault("schemas/", [whole])
    return Contracts({}, problems, dropped)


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
    paths = load_yaml(openapi_text)["paths"]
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


# ---------------------------------------------------------------- earlier files

#: marks a file that a later re-run did not replace
EARLIER_MARK = "EARLIER FILE"


def is_earlier(content: str) -> bool:
    return f"{EARLIER_MARK}: " in content[:600]  # the mark is in the header


def mark_earlier(name: str, content: str, basis: str) -> str:
    """A labelled export with a second header line saying what it was made from. The file stays
    valid, and an already marked file keeps its first mark."""
    if is_earlier(content):
        return content
    note = (
        f"{EARLIER_MARK}: made from {basis}, not from the latest revision. "
        "It has not been regenerated."
    )
    if name.endswith(".json"):
        data = json.loads(content)
        comment = data.pop("$comment", "")
        return json.dumps({"$comment": f"{comment} | {note}", **data}, indent=2) + "\n"
    prefix = "# " if name.endswith((".yaml", ".yml")) else "> "
    head, _, rest = content.partition("\n")
    return f"{head}\n{prefix}{note}\n{rest}"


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
