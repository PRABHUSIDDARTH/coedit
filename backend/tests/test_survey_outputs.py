"""Checks on what the council returns for the two new stages, and labelling of exports."""

import json

import pytest
import yaml

from app.council.survey import LABEL
from app.council.survey import outputs as O

KNOWN = {"S1", "C1", "M1"}
ORIGINAL = """Plot Pal: a web app for allotment gardens.
Members book shared tools on a shared calendar.
It will cost each member a small monthly fee."""
PLAN = """Plot Pal: a web app for allotment gardens.
Members book shared tools on a shared calendar.
It will be free to use for every member.
The calendar sends a reminder the day before a booking."""
FEE = "It will cost each member a small monthly fee."
FREE = "It will be free to use for every member."
REMINDER = "The calendar sends a reminder the day before a booking."


def revision(changes: object, plan: str = PLAN) -> str:
    body = changes if isinstance(changes, str) else json.dumps(changes)
    return f"=== FILE: revised_plan.md ===\n{plan}\n=== FILE: changes.json ===\n{body}\n"


def change(
    *ids: str, before: object = FEE, after: object = FREE, text: str = "Drop the fee"
) -> dict:
    return {
        "change": text,
        "why": "asked for",
        "finding_ids": list(ids),
        "plan_before_quote": before,
        "plan_after_quote": after,
    }


def parse(changes: object, plan: str = PLAN) -> O.Revision:
    return O.parse_revision(revision(changes, plan), KNOWN, ORIGINAL)


def test_changes_with_true_quotes_are_verified() -> None:
    got = parse([change("C1"), change("M1", "S1", before=None, after=REMINDER, text="Remind")])
    assert got.plan == PLAN
    assert [c["finding_ids"] for c in got.changes] == [["C1"], ["M1", "S1"]]
    assert got.changes[1]["plan_before_quote"] is None and got.rejected == []


def test_whitespace_differences_in_a_quote_do_not_matter() -> None:
    got = parse([change("C1", before="It  will cost each\nmember a small monthly fee.",
                        after="It will be free to use\n   for every member.")])  # fmt: skip
    assert len(got.changes) == 1


def test_an_empty_or_null_string_means_a_pure_addition() -> None:
    for none in (None, "", "  ", "null"):
        got = parse([change("C1", before=none, after=REMINDER)])
        assert got.changes[0]["plan_before_quote"] is None


SHARED = "Members book shared tools on a shared calendar."


@pytest.mark.parametrize(
    ("claim", "reason"),
    [
        (change("Z9"), "no_citable_finding"),
        (change(), "no_citable_finding"),
        (change("C1", after=None), "no_after_quote"),
        (change("C1", after="free"), "no_after_quote"),  # too short to show anything
        (change("C1", after="It will be free, with donations."), "after_not_in_revised_plan"),
        (change("C1", before="It costs ten pounds a month."), "before_not_in_original_plan"),
        # the shapes of the first real run: text that was there all along
        (change("C1", before=None, after=SHARED), "after_already_in_original_plan"),
        (change("C1", before=FEE, after=SHARED), "after_already_in_original_plan"),
        (change("C1", before=SHARED, after=REMINDER), "before_still_in_revised_plan"),
        (change("C1", before=7), "before_not_in_original_plan"),
    ],
)
def test_claims_that_cannot_be_verified_are_dropped_with_a_reason(claim, reason: str) -> None:
    got = parse([claim, change("C1")])
    assert len(got.changes) == 1
    assert [r["unverified_reason"] for r in got.rejected] == [reason]


def test_unknown_ids_are_removed_from_a_change_that_also_cites_a_real_one() -> None:
    (kept,) = parse([change("C1", "Z9")]).changes
    assert kept["finding_ids"] == ["C1"] and kept["unknown_findings"] == ["Z9"]


def test_a_revision_with_nothing_verified_is_returned_not_raised() -> None:
    got = parse([change("Z1"), "Add reminders"])
    assert got.changes == [] and len(got.rejected) == 2
    assert got.rejected[1]["unverified_reason"] == "not_a_change"
    assert parse([]).changes == []


def test_fenced_file_blocks_are_unwrapped() -> None:
    text = revision("```json\n" + json.dumps([change("C1")]) + "\n```")
    assert len(O.parse_revision(text, KNOWN, ORIGINAL).changes) == 1
    fenced = f"```\n{revision([change('C1')])}```"
    assert O.parse_revision(fenced, KNOWN, ORIGINAL).plan == PLAN


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("no markers", "revised_plan.md is missing"),
        (revision([change("C1")], plan=" "), "revised_plan.md is missing"),
        ("=== FILE: revised_plan.md ===\nplan\n", "changes.json is missing"),
        (revision("not json"), "changes.json is not valid JSON"),
        (revision({"change": "x"}), "changes.json must be a list"),
    ],
)
def test_unusable_revisions(text: str, reason: str) -> None:
    with pytest.raises(O.UnusableOutput, match=reason):
        O.parse_revision(text, KNOWN, ORIGINAL)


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


def operation(method: str, body: str = "", responses: str = "") -> str:
    ok = responses or (
        "        '200':\n          description: ok\n          content:\n"
        "            application/json:\n              schema:\n"
        "                type: array\n                items: {$ref: '#/components/schemas/Item'}\n"
    )
    return (
        "openapi: 3.0.3\ninfo: {title: a, version: '1'}\npaths:\n  /items:\n"
        f"    {method}:\n{body}      responses:\n{ok}"
        "components:\n  schemas:\n    Item: {type: object}\n"
    )


BODY = (
    "      requestBody:\n        content:\n          application/json:\n"
    "            schema: {$ref: '#/components/schemas/Item'}\n"
)


@pytest.mark.parametrize("method", ["post", "put", "patch"])
def test_writing_operations_need_a_request_body_schema(method: str) -> None:
    assert O.check_openapi(operation(method, BODY)) == []
    for bad in ("", "      requestBody: {content: {}}\n",
                "      requestBody: {content: {application/json: {}}}\n"):  # fmt: skip
        assert any("request body" in p for p in O.check_openapi(operation(method, bad))), bad


def test_get_and_delete_need_no_request_body_and_204_needs_no_schema() -> None:
    assert O.check_openapi(operation("get")) == []
    gone = "        '204':\n          description: gone\n"
    assert O.check_openapi(operation("delete", responses=gone)) == []


@pytest.mark.parametrize(
    ("responses", "problem"),
    [
        ("        '200': {description: ok}\n", "no 2xx response with a schema"),
        ("        '404': {description: no}\n", "no 2xx response with a schema"),
        ("        '200': {description: ok, content: {application/json: {}}}\n", "has no schema"),
        (
            (
                "        '200': {description: ok, content: {application/json: "
                "{schema: {type: object}}}}\n"
            ),
            "does not $ref a component",
        ),
        (
            (
                "        '200': {description: ok, content: {application/json: "
                "{schema: {$ref: '#/components/schemas/Missing'}}}}\n"
            ),
            "unresolved",
        ),
    ],
)
def test_response_schemas_must_ref_components_that_exist(responses: str, problem: str) -> None:
    found = O.check_openapi(operation("get", responses=responses))
    assert any(problem in p for p in found), found


def test_a_response_or_request_body_kept_in_components_is_followed() -> None:
    text = """openapi: 3.0.3
info: {title: a, version: '1'}
paths:
  /items:
    post:
      requestBody: {$ref: '#/components/requestBodies/New'}
      responses:
        '201': {$ref: '#/components/responses/Made'}
components:
  schemas: {Item: {type: object}}
  requestBodies:
    New: {content: {application/json: {schema: {$ref: '#/components/schemas/Item'}}}}
  responses:
    Made: {description: ok, content: {application/json: {schema: {$ref: '#/components/schemas/Item'}}}}
"""
    assert O.check_openapi(text) == []


# --- architecture ------------------------------------------------------------------------

API = """openapi: 3.0.3
info: {title: a, version: '1'}
paths:
  /tools/{toolId}/bookings:
    get: {responses: {'204': {description: ok}}}
    post: {responses: {'204': {description: ok}}}
  /members:
    get: {responses: {'204': {description: ok}}}
"""
GOOD_ARCH = """# Architecture
## Components
Assumption: a web front end.
## API
- `GET /tools/{id}/bookings` lists bookings.
- POST /tools/:toolId/bookings
- **GET** /members.
Uploads live in /var/data and the and/or rule applies.
"""


def test_the_allowed_endpoint_list_comes_from_the_openapi_file() -> None:
    assert O.openapi_endpoints(API) == [
        "GET /tools/{toolId}/bookings", "POST /tools/{toolId}/bookings", "GET /members",
    ]  # fmt: skip


def test_an_architecture_that_keeps_to_the_contract_passes() -> None:
    assert O.check_architecture(GOOD_ARCH, API) == []
    assert len(O.named_endpoints(GOOD_ARCH)) == 3


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("Components:\n- web\nAPI:\n- GET /members\n", "fewer than 3 headings"),
        ("# a\n## b\n```\n## not a heading\n```\n", "fewer than 3 headings"),
        (GOOD_ARCH + "- POST /auth/login\n", "POST /auth/login"),
        (GOOD_ARCH + "- DELETE /members\n", "DELETE /members"),
        (GOOD_ARCH + "| POST | `/rent/pay` |\n", "POST /rent/pay"),
    ],
)
def test_architecture_problems(text: str, problem: str) -> None:
    found = O.check_architecture(text, API)
    assert any(problem in p for p in found), found


def test_the_first_real_architecture_would_fail_both_ways() -> None:
    old = "Components:\n- x\nAPI:\n- User sign-in: POST /auth/register, POST /auth/login\n"
    found = O.check_architecture(old, API)
    assert len(found) == 3
