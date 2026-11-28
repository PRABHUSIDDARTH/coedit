"""Checks on what the council returns for the two new stages, and labelling of exports."""

import json

import pytest
import yaml

from app.council.survey import LABEL
from app.council.survey import outputs as O

KNOWN = {"S1", "C1", "M1"}
PLAN = "## Plan\nA rota planner with reminders and no volunteer accounts."


def revision(changes: object, plan: str = PLAN) -> str:
    body = changes if isinstance(changes, str) else json.dumps(changes)
    return f"=== FILE: revised_plan.md ===\n{plan}\n=== FILE: changes.json ===\n{body}\n"


def change(*ids: str, text: str = "Add reminders") -> dict:
    return {"change": text, "why": "asked for", "findings": list(ids)}


def test_a_revision_with_cited_changes() -> None:
    got = O.parse_revision(revision([change("M1"), change("C1", "S1")]), KNOWN)
    assert got.plan == PLAN
    assert [c["findings"] for c in got.changes] == [["M1"], ["C1", "S1"]]
    assert got.rejected == []


def test_changes_that_cite_nothing_real_are_set_aside_and_counted() -> None:
    got = O.parse_revision(
        revision([change("M1", "Z9"), change("Z9", text="Add a blockchain"), change(text="x")]),
        KNOWN,
    )
    assert got.changes == [change("M1") | {"unknown_findings": ["Z9"]}]
    assert [c["change"] for c in got.rejected] == ["Add a blockchain", "x"]


def test_fenced_file_blocks_are_unwrapped() -> None:
    text = revision("```json\n" + json.dumps([change("M1")]) + "\n```")
    assert O.parse_revision(text, KNOWN).changes == [change("M1")]
    assert O.parse_revision(f"```\n{revision([change('M1')])}```", KNOWN).plan == PLAN


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("no markers", "revised_plan.md is missing"),
        (revision([change("M1")], plan=" "), "revised_plan.md is missing"),
        ("=== FILE: revised_plan.md ===\nplan\n", "changes.json is missing"),
        (revision("not json"), "changes.json is not valid JSON"),
        (revision({"change": "x"}), "changes.json must be a list"),
        (revision([]), "no change cites a real finding"),
        (revision([change("Z1")]), "no change cites a real finding"),
        (revision([{"change": "x", "findings": "M1"}]), "no change cites a real finding"),
        (revision(["Add reminders"]), "no change cites a real finding"),
    ],
)
def test_unusable_revisions(text: str, reason: str) -> None:
    with pytest.raises(O.UnusableOutput, match=reason):
        O.parse_revision(text, KNOWN)


# --- contracts ---------------------------------------------------------------------------

OPENAPI = """openapi: 3.0.3
info:
  title: Rota
  version: "1"
paths:
  /shifts/{id}:
    parameters:
      - {name: id, in: path, required: true, schema: {type: string}}
    get:
      responses:
        200:
          description: ok
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Shift"}
components:
  schemas:
    Shift: {type: object}
"""
SCHEMA = '{"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}'


def test_a_good_openapi_document_and_schema_have_no_problems() -> None:
    assert O.check_openapi(OPENAPI) == []
    assert O.check_json_schema(SCHEMA) == []


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("a: [", "not valid YAML"),
        ("- 1\n- 2", "not a mapping"),
        (
            "openapi: '2.0'\ninfo: {title: a, version: '1'}\npaths: {/a: {get: {responses: {200: {}}}}}",
            "openapi must be a 3.x",
        ),
        ("openapi: 3.0.3\npaths: {/a: {get: {responses: {200: {}}}}}", "info"),
        ("openapi: 3.0.3\ninfo: {title: a, version: '1'}\npaths: {}", "paths"),
        (
            "openapi: 3.0.3\ninfo: {title: a, version: '1'}\npaths: {a: {get: {responses: {200: {}}}}}",
            "must start with /",
        ),
        (
            "openapi: 3.0.3\ninfo: {title: a, version: '1'}\npaths: {/a: {summary: x}}",
            "no operation",
        ),
        ("openapi: 3.0.3\ninfo: {title: a, version: '1'}\npaths: {/a: {get: {}}}", "no responses"),
        (OPENAPI.replace("#/components/schemas/Shift", "#/components/schemas/Nope"), "unresolved"),
        (OPENAPI.replace("#/components/schemas/Shift", "http://example.com/s.yaml"), "external"),
        ("x: !!python/object/apply:os.system [id]", "not valid YAML"),
    ],
)
def test_openapi_problems(text: str, problem: str) -> None:
    assert any(problem in p for p in O.check_openapi(text)), O.check_openapi(text)


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("{", "not valid JSON"),
        ("[1]", "not a JSON object"),
        ('{"title": "x"}', "describes nothing"),
        ('{"type": "object", "properties": []}', "properties"),
        ('{"type": "object", "required": "id"}', "required"),
        ('{"type": "banana"}', "type"),
    ],
)
def test_schema_problems(text: str, problem: str) -> None:
    assert any(problem in p for p in O.check_json_schema(text)), O.check_json_schema(text)


def contracts(**files: str) -> str:
    return "".join(f"=== FILE: {name} ===\n{body}\n" for name, body in files.items())


def test_only_valid_contract_files_are_kept_and_the_rest_are_reported() -> None:
    text = (
        f"=== FILE: openapi.yaml ===\n```yaml\n{OPENAPI}```\n"
        f"=== FILE: schemas/shift.schema.json ===\n{SCHEMA}\n"
        "=== FILE: schemas/bad.schema.json ===\n{\n"
        "=== FILE: ../../etc/passwd ===\nx\n"
    )
    got = O.parse_contracts(text)
    assert set(got.files) == {"openapi.yaml", "schemas/shift.schema.json"}
    assert set(got.problems) == {"schemas/bad.schema.json"}
    assert not got.ok


def test_complete_contracts_are_ok_and_missing_parts_are_not() -> None:
    both = (
        f"=== FILE: openapi.yaml ===\n{OPENAPI}=== FILE: schemas/shift.schema.json ===\n{SCHEMA}\n"
    )
    assert O.parse_contracts(both).ok
    only_api = O.parse_contracts(f"=== FILE: openapi.yaml ===\n{OPENAPI}")
    assert not only_api.ok and "schemas/" in only_api.problems
    nothing = O.parse_contracts("sorry")
    assert nothing.files == {} and set(nothing.problems) == {"openapi.yaml", "schemas/"}


def test_labelled_exports_carry_the_line_and_still_parse() -> None:
    api = O.labelled("openapi.yaml", OPENAPI)
    assert api.startswith(f"# {LABEL}\n") and yaml.safe_load(api) == yaml.safe_load(OPENAPI)
    schema = json.loads(O.labelled("schemas/shift.schema.json", SCHEMA))
    assert schema["$comment"] == LABEL and O.check_json_schema(json.dumps(schema)) == []
    kept = json.loads(O.labelled("x.schema.json", '{"type": "object", "$comment": "mine"}'))
    assert kept["$comment"] == f"{LABEL} | mine"
    assert json.loads(O.labelled("changes.json", "[1]")) == {"$comment": LABEL, "items": [1]}
    assert O.labelled("AGENTS.md", "# AGENTS.md\n") == f"> {LABEL}\n\n# AGENTS.md\n"


def test_plan_diff_lists_what_was_added_and_removed() -> None:
    diff = O.plan_diff("one\ntwo\nthree", "one\n2\nthree\nfour")
    assert diff == [
        {"op": "same", "text": "one"},
        {"op": "del", "text": "two"},
        {"op": "add", "text": "2"},
        {"op": "same", "text": "three"},
        {"op": "add", "text": "four"},
    ]
