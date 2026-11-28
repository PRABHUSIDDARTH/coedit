"""Checks on what the council returns for the two new stages, and labelling of exports."""

import json

import pytest
import yaml

from app.council.survey import LABEL
from app.council.survey import outputs as O

CITABLE = {"S1", "C1", "M1"}
NOT_CITABLE = {"G1": "assigned_attribute", "C9": "below_threshold"}
ORIGINAL = """Plot Pal: a web app for allotment gardens.
Members book shared tools on a shared calendar.
The committee records plot rents.
It will cost each member a small monthly fee."""
FEE = "It will cost each member a small monthly fee."
RENTS = "The committee records plot rents."


def patch(
    op: str = "replace",
    find: object = FEE,
    text: object = "It will be free.",
    ids: object = ("C1",),
    why: str = "asked for",
) -> dict:
    out = {"op": op, "find": find, "text": text, "finding_ids": ids, "rationale": why}
    out["finding_ids"] = list(ids) if isinstance(ids, tuple) else ids
    return out


def apply(patches: object, original: str = ORIGINAL) -> O.Revision:
    body = patches if isinstance(patches, str) else json.dumps(patches)
    return O.parse_patches(body, original, CITABLE, NOT_CITABLE)


def reasons(revision: O.Revision) -> list[str]:
    return [r["reason"] for r in revision.rejected]


MEMBERS = "Members book shared tools on a shared calendar."


def test_replace_insert_after_and_delete_make_the_revised_plan() -> None:
    got = apply(
        [
            patch("replace", FEE, "It will be free."),
            patch("insert_after", MEMBERS, "Reminders go out the day before.", ("M1",)),
            patch("delete", RENTS, None, ("S1",)),
        ]
    )
    assert reasons(got) == [] and len(got.applied) == 3
    assert got.plan == (
        "Plot Pal: a web app for allotment gardens.\n"
        "Members book shared tools on a shared calendar.\n"
        "Reminders go out the day before.\n"
        "It will be free."
    )


def test_the_revised_plan_is_only_what_applied_patches_produce() -> None:
    got = apply([patch(find="A sentence that is not there."), patch(ids=("Z9",))])
    assert got.plan == ORIGINAL and got.applied == [] and len(got.rejected) == 2
    assert apply([]).plan == ORIGINAL


def test_patches_are_found_in_the_original_not_in_each_others_output() -> None:
    got = apply(
        [patch(find=FEE, text="It will be free."), patch(find="It will be free.", text="No.")]
    )
    assert len(got.applied) == 1 and reasons(got) == ["find_not_in_plan"]


def test_order_does_not_change_the_result() -> None:
    two = [patch(find=FEE), patch("insert_after", RENTS, "Rents are shown to members.", ("M1",))]
    assert apply(two).plan == apply(two[::-1]).plan


def test_whitespace_runs_do_not_matter_when_matching() -> None:
    got = apply([patch(find="It will   cost each\nmember a small monthly fee.")])
    assert got.plan.endswith("\nIt will be free.")
    wrapped = apply(
        [patch(find="Members book on a shared calendar.", text="Members book.")],
        "Members book on a shared\ncalendar.",
    )
    assert wrapped.plan == "Members book."


def test_find_must_match_exactly_once() -> None:
    twice = "We meet weekly. We meet weekly."
    assert reasons(apply([patch(find="We meet weekly.")], twice)) == ["find_not_unique"]
    assert reasons(apply([patch(find="It will cost every member.")])) == ["find_not_in_plan"]


def test_matching_is_literal_and_case_sensitive() -> None:
    lower = "it will cost each member a small monthly fee."
    assert reasons(apply([patch(find=lower)])) == ["find_not_in_plan"]
    assert reasons(apply([patch(find="It will cost .* fee.")])) == ["find_not_in_plan"]


# --- whole sentences ------------------------------------------------------------------------

LIST = """# Plot Pal
- Members book tools.
- Members share seeds. They also swap produce.
1. The committee records rents.
It is free for e.g. students and guests. It runs on phones."""


def test_sentences_are_found_in_paragraphs_and_lists() -> None:
    assert O.sentences(LIST) == [
        "Plot Pal",  # a heading is a unit, but has no full stop, so no patch can target it
        "Members book tools.",
        "Members share seeds.",
        "They also swap produce.",
        "The committee records rents.",
        "It is free for e.g. students and guests.",
        "It runs on phones.",
    ]
    assert O.sentences("It costs 3.50 a month. Pay i.e. Monthly.") == [
        "It costs 3.50 a month.",
        "Pay i.e. Monthly.",
    ]
    assert O.sentences("Members book on a shared\ncalendar. Done.") == [
        "Members book on a shared\ncalendar.",
        "Done.",
    ]


@pytest.mark.parametrize(
    "find",
    [
        "Members book shared tools",  # the start of a sentence only
        "shared tools on a shared calendar.",  # its end only
        "calendar.\nThe committee",  # across two halves
        "ach member a small",  # inside words
        "Members book shared tools on a shared calendar",  # without its full stop
    ],
)
def test_replace_and_delete_need_whole_sentences(find: str) -> None:
    for op in ("replace", "delete"):
        got = apply([patch(op, find, None if op == "delete" else "Something else.")])
        assert reasons(got)[0] in ("find_not_whole_sentences", "find_not_in_plan"), find
        assert got.plan == ORIGINAL


def test_several_whole_sentences_can_be_replaced_together() -> None:
    got = apply([patch(find=f"{RENTS}\n{FEE}", text="Rents are free. There is no fee.")])
    assert got.plan.endswith("calendar.\nRents are free. There is no fee.")


@pytest.mark.parametrize(
    "text",
    [
        " and a secure sign-in process.",  # starts mid-sentence
        "and members get a key.",
        "Members get a key",  # no full stop
        "Members get a key:",
        ", with a key.",
    ],
)
def test_new_text_must_be_whole_sentences(text: str) -> None:
    for item in (patch(text=text), patch("insert_after", RENTS, text, ("M1",))):
        assert reasons(apply([item])) == ["text_not_whole_sentences"], text


@pytest.mark.parametrize(
    "text",
    [
        "Members get a key!",
        "Is it free?",
        'Members say "yes."',
        "- Members get a key.",
        "2 keys each (spares too.)",
    ],
)
def test_these_count_as_whole_sentences(text: str) -> None:
    assert reasons(apply([patch(text=text)])) == []


BROKEN_PLAN = """Plot Pal: a web app for community allotment gardens.
Version one has member sign-in by email, the tool calendar, the surplus board and a rent list."""
BROKEN_RESULT = (
    "Version one has member sign-in by email, and a secure sign-in process. the tool calendar, "
    "the surplus board and a rent list."
)


def test_the_secure_sign_in_patch_of_the_last_run_is_refused() -> None:
    as_sent = patch("insert_after", "Version one has member sign-in by email,",
                    " and a secure sign-in process.", ("M1",))  # fmt: skip
    got = apply([as_sent], BROKEN_PLAN)
    assert reasons(got) == ["insert_not_at_sentence_end"] and got.plan == BROKEN_PLAN
    # even after a real sentence end, text that starts mid-sentence is refused
    after_title = patch("insert_after", "Plot Pal: a web app for community allotment gardens.",
                        " and a secure sign-in process.", ("M1",))  # fmt: skip
    assert reasons(apply([after_title], BROKEN_PLAN)) == ["text_not_whole_sentences"]
    # and the sanity check would catch the broken result by itself
    assert O.new_violations(BROKEN_PLAN, BROKEN_RESULT) == ["lowercase_sentence_start"]


def test_insert_after_needs_the_anchor_to_end_a_sentence_but_not_to_start_one() -> None:
    got = apply([patch("insert_after", "on a shared calendar.", "Reminders go out.", ("M1",))])
    assert reasons(got) == [] and f"{MEMBERS}\nReminders go out.\n" in got.plan
    mid = apply([patch("insert_after", "Members share seeds.", "Seeds are free.", ("M1",))], LIST)
    assert "- Members share seeds. Seeds are free. They also swap produce." in mid.plan
    cut = apply([patch("insert_after", "It will cost each member", "Now.", ("M1",))])
    assert reasons(cut) == ["insert_not_at_sentence_end"]


def test_two_insertions_after_the_same_sentence_keep_their_order() -> None:
    got = apply([patch("insert_after", RENTS, "First."), patch("insert_after", RENTS, "Second.")])
    assert f"{RENTS}\nFirst.\nSecond.\n" in got.plan


def test_deleting_sentences_leaves_tidy_lines() -> None:
    first = apply([patch("delete", "Members share seeds.", None)], LIST)
    assert "\n- They also swap produce.\n" in first.plan  # the bullet keeps the rest of its line
    item = apply([patch("delete", "The committee records rents.", None)], LIST)
    assert "1." not in item.plan  # a list item with nothing left goes entirely
    last = apply([patch("delete", "They also swap produce.", None)], LIST)
    assert "\n- Members share seeds.\n" in last.plan
    middle = apply([patch("delete", "Two.", None)], "One. Two. Three.")
    assert middle.plan == "One. Three."
    start = apply([patch("delete", "One.", None)], "One. Two.\nThree.")
    assert start.plan == "Two.\nThree."
    whole = apply([patch("delete", RENTS, None)])
    assert "\n\n" not in whole.plan and RENTS not in whole.plan


# --- the sanity check -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("It is free. members agree.", "lowercase_sentence_start"),
        ("It is free..", "doubled_punctuation"),
        ("It is free,, mostly.", "doubled_punctuation"),
        ("It is free, .", "doubled_punctuation"),
        ("It is  free.", "doubled_space"),
        ("It is free.\n\nMembers agree.", "empty_line"),
    ],
)
def test_a_patch_that_breaks_the_text_is_rejected_and_counted(text: str, kind: str) -> None:
    good = patch("insert_after", RENTS, "Rents are listed.", ("M1",))
    got = apply([patch(text=text), good])
    assert reasons(got) == ["breaks_sentences"] and kind in got.rejected[0]["detail"]
    assert len(got.applied) == 1 and text not in got.plan  # the other patch still applies


def test_only_new_faults_count_so_a_quirk_in_the_users_plan_blocks_nothing() -> None:
    quirky = "We use e.g. a calendar.  it has quirks..\n\nThe fee is small."
    got = apply([patch(find="The fee is small.", text="The fee is zero.")], quirky)
    assert reasons(got) == [] and got.plan.endswith("The fee is zero.")


def test_abbreviations_and_ellipses_are_not_faults() -> None:
    for text in (
        "We take e.g., cash and i.e. coins.",
        "It grows vs. last year.",
        "Wait... Then go.",
    ):
        assert reasons(apply([patch(text=text)])) == [], text


def test_deleting_the_whole_plan_is_refused() -> None:
    assert reasons(apply([patch("delete", "Only one.", None)], "Only one.")) == ["breaks_sentences"]


@pytest.mark.parametrize(
    ("bad", "reason"),
    [
        (patch(op="rewrite"), "unknown_op"),
        (patch(op=None), "unknown_op"),
        (patch(find=""), "no_find"),
        (patch(find=7), "no_find"),
        (patch(text=""), "no_text"),
        (patch(text=None), "no_text"),
        (patch("insert_after", RENTS, "  "), "no_text"),
        # the failure of both earlier runs: the "new" text was the unchanged line
        (patch(find=FEE, text=FEE), "no_change"),
        (patch(find=FEE, text="It will  cost each member a small monthly fee. "), "no_change"),
        (patch("insert_after", RENTS, FEE), "text_already_in_plan"),
        (patch(ids=()), "no_finding_ids"),
        (patch(ids="C1"), "no_finding_ids"),
        (patch(ids=("Z9",)), "unknown_finding"),
        (patch(ids=("C1", "Z9")), "unknown_finding"),  # every cited id has to be good
        (patch(ids=("G1",)), "assigned_attribute_finding"),
        (patch(ids=("C1", "G1")), "assigned_attribute_finding"),
        (patch(ids=("C9",)), "finding_below_threshold"),
        ("add reminders", "not_a_patch"),
    ],
)
def test_rejected_patches_carry_a_reason(bad: object, reason: str) -> None:
    got = apply([bad, patch("insert_after", RENTS, "A good one.", ("M1",))])
    assert reasons(got) == [reason] and len(got.applied) == 1


def test_applied_patches_record_what_they_did() -> None:
    (done,) = apply([patch()]).applied
    assert done == {
        "op": "replace",
        "find": FEE,
        "text": "It will be free.",
        "finding_ids": ["C1"],
        "rationale": "asked for",
    }
    assert O.rejected_by_reason(apply([patch(), patch(), patch(ids=("Z9",))]).rejected) == {
        "overlaps_earlier_patch": 1,
        "unknown_finding": 1,
    }


@pytest.mark.parametrize(
    "wrapped",
    [
        "```json\n{}\n```",
        "=== FILE: patches.json ===\n{}\n",
        '{{"patches": {}}}',
        "Here are the patches:\n{}\nDone.",
    ],
)
def test_the_list_may_be_fenced_wrapped_or_surrounded(wrapped: str) -> None:
    assert len(apply(wrapped.format(json.dumps([patch()]))).applied) == 1


@pytest.mark.parametrize(
    "text",
    [
        "",
        "no patches today",
        "[1, 2",
        '{"changes": []}',
        '"a string"',
        '[{"op": "delete", "op": "replace", "find": "x"}]',
    ],
)
def test_replies_that_are_not_a_patch_list_are_unusable(text: str) -> None:
    with pytest.raises(O.UnusableOutput, match="patch list"):
        apply(text)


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
    for bad in (
        "",
        "      requestBody: {content: {}}\n",
        "      requestBody: {content: {application/json: {}}}\n",
    ):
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
        "GET /tools/{toolId}/bookings",
        "POST /tools/{toolId}/bookings",
        "GET /members",
    ]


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


# --- duplicate keys ------------------------------------------------------------------------

#: the shape the model wrote in both N=50 and N=200 runs: the same path twice
RENT_TWICE = """openapi: 3.0.0
info: {title: Plot Pal API, version: 1.0.0}
paths:
  /rent_list:
    get:
      responses:
        '200':
          description: ok
          content: {application/json: {schema: {$ref: '#/components/schemas/rent'}}}
  /rent_list:
    post:
      requestBody: {content: {application/json: {schema: {$ref: '#/components/schemas/rent'}}}}
      responses:
        '200':
          description: ok
          content: {application/json: {schema: {$ref: '#/components/schemas/rent'}}}
components:
  schemas: {rent: {type: object}}
"""


def test_the_rent_list_declared_twice_is_a_contract_failure() -> None:
    assert O.check_openapi(RENT_TWICE) == ["duplicate mapping key: /rent_list"]
    got = O.parse_contracts(
        f"=== FILE: openapi.yaml ===\n{RENT_TWICE}=== FILE: schemas/a.schema.json ===\n{SCHEMA}\n"
    )
    assert "openapi.yaml" not in got.files and not got.ok


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("openapi: 3.0.0\nopenapi: 3.1.0\n", "openapi"),
        ("a:\n  b:\n    c: 1\n    c: 2\n", "c"),
        ("a: [{x: 1, x: 2}]\n", "x"),
        ("responses:\n  200: a\n  '200': b\n", "200"),  # the same status written two ways
    ],
)
def test_duplicate_keys_are_found_at_any_depth(text: str, key: str) -> None:
    assert O.check_openapi(text) == [f"duplicate mapping key: {key}"]


def test_merge_keys_and_repeats_in_different_mappings_are_fine() -> None:
    text = "base: &b {a: 1}\nuse:\n  <<: *b\n  a: 2\nother:\n  a: 3\n"
    assert not any("duplicate" in p for p in O.check_openapi(text))
    assert O.check_openapi(OPENAPI) == []


def test_duplicate_keys_in_a_json_schema_are_a_failure_too() -> None:
    assert O.check_json_schema('{"type": "object", "type": "array"}') == [
        "duplicate mapping key: type"
    ]


# --- marking files that were not regenerated ----------------------------------------------


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("AGENTS.md", "# AGENTS.md\nbody\n"),
        ("openapi.yaml", OPENAPI),
        ("schemas/shift.schema.json", SCHEMA),
    ],
)
def test_an_earlier_file_is_marked_in_its_own_format_and_only_once(name, content) -> None:
    labelled = O.labelled(name, content)
    marked = O.mark_earlier(name, labelled, "the original plan")
    assert O.is_earlier(marked) and not O.is_earlier(labelled)
    assert LABEL in marked and "from the original plan" in marked
    assert O.mark_earlier(name, marked, "an earlier revised plan") == marked
    if name.endswith(".yaml"):
        assert yaml.safe_load(marked) == yaml.safe_load(content)
        assert marked.splitlines()[1].startswith(f"# {O.EARLIER_MARK}")
    elif name.endswith(".json"):
        assert O.check_json_schema(marked) == []
    else:
        assert marked.splitlines()[:2] == [f"> {LABEL}", marked.splitlines()[1]]
        assert marked.splitlines()[1].startswith(f"> {O.EARLIER_MARK}")
        assert "# AGENTS.md\nbody" in marked


def test_the_words_inside_a_file_do_not_make_it_look_marked() -> None:
    assert not O.is_earlier(O.labelled("PRD.md", "x\n" * 400 + O.EARLIER_MARK + ": text"))
