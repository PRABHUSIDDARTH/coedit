"""Checks on what the council returns for the two new stages, and labelling of exports."""

import json

import pytest
import yaml

from app.config import Settings, get_settings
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


# --- patches that change nothing, or repeat a sentence --------------------------------------

#: the six lines of the real plan, and the two real patches of the last run
PLOT_PAL = """Plot Pal: a web app for community allotment gardens.
Members book shared tools such as the rotavator and the shredder on a shared calendar.
Gardeners post surplus seedlings and produce so that neighbours can claim them.
The committee records plot rents and who has paid.
Version one has member sign-in by email, the tool calendar, the surplus board and a rent list.
It will cost each member a small monthly fee."""
SIGN_IN = (
    "Version one has member sign-in by email, the tool calendar, the surplus board and a rent list."
)
RECORDS = "The committee records plot rents and who has paid."
RECORDS_AGAIN = (
    "The committee records plot rents and who has paid, ensuring transparency and accountability."
)


def test_the_comma_only_patch_of_the_last_run_changes_nothing() -> None:
    comma = SIGN_IN.replace("surplus board and", "surplus board, and")
    got = apply([patch(find=SIGN_IN, text=comma, ids=("M1",))], PLOT_PAL)
    assert reasons(got) == ["no_op"] and got.plan == PLOT_PAL and got.applied == []


@pytest.mark.parametrize(
    "text",
    [
        "it will cost each member a small monthly fee.",
        "It will cost each member a small, monthly fee!",
        "It will cost each member a small\u2014monthly fee?",
    ],
)
def test_case_spacing_and_punctuation_alone_are_no_change(text: str) -> None:
    got = apply([patch(find=FEE, text=text[0].upper() + text[1:])])
    assert reasons(got) == ["no_op"]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("The fee is $5.", "The fee is \u20ac5."),
        ("We keep 5% back.", "We keep 5 back."),
        ("Put it in it's shed.", "Put it in its shed."),
        ("The fee is 1.5 pounds.", "The fee is 15 pounds."),
    ],
)
def test_signs_that_carry_meaning_still_count_as_a_change(old: str, new: str) -> None:
    assert reasons(apply([patch(find=old, text=new)], old)) == []


def test_the_committee_sentence_of_the_last_run_is_a_near_duplicate() -> None:
    as_sent = patch("insert_after", RECORDS, RECORDS_AGAIN, ("C1",))
    got = apply([as_sent], PLOT_PAL)
    assert reasons(got) == ["near_duplicate"] and got.plan == PLOT_PAL
    assert got.rejected[0]["detail"] == {"similar_to": RECORDS, "similarity": 0.82}
    # rewriting that very sentence is not a duplicate of anything
    rewrite = apply([patch(find=RECORDS, text=RECORDS_AGAIN)], PLOT_PAL)
    assert reasons(rewrite) == [] and RECORDS not in rewrite.plan


def test_which_measure_catches_the_real_case() -> None:
    assert O.similarity(RECORDS, RECORDS_AGAIN) == pytest.approx(0.818, abs=0.001)
    assert O.NEAR_DUPLICATE == 0.8


def test_a_replacement_may_not_repeat_another_sentence() -> None:
    got = apply([patch(find=SIGN_IN, text=RECORDS_AGAIN)], PLOT_PAL)
    assert reasons(got) == ["near_duplicate"]
    two = f"Members sign in with a code. {RECORDS}"
    assert reasons(apply([patch(find=SIGN_IN, text=two)], PLOT_PAL)) == ["near_duplicate"]


def test_replacing_two_sentences_may_keep_one_of_them() -> None:
    both = f"{RECORDS}\n{SIGN_IN}"
    got = apply([patch(find=both, text=f"{RECORDS} Members sign in with a code.")], PLOT_PAL)
    assert reasons(got) == []


def test_two_patches_may_not_add_the_same_thing_twice() -> None:
    first = patch("insert_after", RECORDS, "Members get a reminder before rent is due.", ("M1",))
    second = patch("insert_after", SIGN_IN, "Members get a reminder before the rent is due.")
    got = apply([first, second], PLOT_PAL)
    assert reasons(got) == ["near_duplicate"] and len(got.applied) == 1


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
        (patch(find=FEE, text=FEE), "no_op"),
        (patch(find=FEE, text="It will  cost each member a small monthly fee. "), "no_op"),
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


def ref(name: str) -> str:
    return f"#/components/schemas/{name}"


def endpoint(method="GET", path="/shifts", request=None, response="Shift", **more) -> dict:
    return {"method": method, "path": path, "summary": "s", "request": request,
            "response": response} | more  # fmt: skip


def component(name="Shift", schema=None) -> dict:
    return {"name": name, "schema": schema or {"type": "object", "properties": {}}}


def contract_json(endpoints: list, components: list | None = None) -> str:
    return json.dumps(
        {"endpoints": endpoints, "components": components or [component()]},
    )


def built(*endpoints: dict, components: list | None = None) -> tuple:
    got = O.parse_contracts(contract_json(list(endpoints), components))
    # every contract test also checks this: all or nothing, and nothing points nowhere
    assert O.dangling_refs(got.files) == [] if got.ok else got.files == {}
    return got, yaml.safe_load(got.files["openapi.yaml"]) if "openapi.yaml" in got.files else None


def test_code_writes_the_openapi_file_and_the_schema_files() -> None:
    got, doc = built(
        endpoint(),
        endpoint("post", "/shifts/{id}/claim", "Claim", ref("Shift")),
        endpoint("DELETE", "/shifts/{id}", None, None),
        components=[
            component(),
            component("Claim", {"type": "object", "properties": {"of": {"$ref": ref("Shift")}}}),
        ],
    )
    assert got.ok and got.dropped == []
    assert set(got.files) == {
        "openapi.yaml",
        "schemas/shift.schema.json",
        "schemas/claim.schema.json",
    }
    assert O.check_openapi(got.files["openapi.yaml"]) == []
    assert "&id" not in got.files["openapi.yaml"]  # no YAML anchors
    assert list(doc["paths"]) == ["/shifts", "/shifts/{id}/claim", "/shifts/{id}"]
    claim = doc["paths"]["/shifts/{id}/claim"]["post"]
    assert claim["requestBody"]["content"]["application/json"]["schema"] == {"$ref": ref("Claim")}
    assert claim["parameters"] == [
        {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}
    ]
    assert doc["paths"]["/shifts/{id}"]["delete"]["responses"] == {
        "204": {"description": "No content"}
    }
    assert "requestBody" not in doc["paths"]["/shifts"]["get"]
    # a schema file stands alone: references point at the other files
    alone = json.loads(got.files["schemas/claim.schema.json"])
    assert alone["properties"]["of"] == {"$ref": "shift.schema.json"}


def test_the_rent_list_given_twice_is_merged_and_the_first_kept() -> None:
    got, doc = built(
        endpoint("GET", "/rent_list", summary="first"),
        endpoint("POST", "/rent_list", "Shift"),
        endpoint("get", "/rent_list/", summary="second"),
        endpoint("GET", "/rent_list", summary="third"),
    )
    assert got.ok, got.problems
    assert got.dropped == ["GET /rent_list", "GET /rent_list"]
    assert list(doc["paths"]) == ["/rent_list"]
    assert set(doc["paths"]["/rent_list"]) == {"get", "post"}
    assert doc["paths"]["/rent_list"]["get"]["summary"] == "first"
    assert got.files["openapi.yaml"].count("/rent_list:") == 1


def test_a_component_given_twice_is_merged_and_the_first_kept() -> None:
    got, doc = built(
        endpoint(),
        components=[component(), component("Shift", {"type": "string"})],
    )
    assert got.ok and got.dropped == ["schema Shift"]
    assert doc["components"]["schemas"]["Shift"]["type"] == "object"


@pytest.mark.parametrize(
    ("endpoints", "components", "problem"),
    [
        ([endpoint("POST")], None, "no request body schema"),
        ([endpoint("PUT")], None, "no request body schema"),
        ([endpoint("PATCH")], None, "no request body schema"),
        ([endpoint(response="Nope")], None, "unresolved"),
        ([endpoint("POST", request="Nope")], None, "unresolved"),
        ([endpoint()], [component("Shift", {"$ref": ref("Gone")})], "unresolved"),
        ([endpoint()], [component("Shift", {"$ref": "http://x/y"})], "external"),
        ([endpoint("FETCH")], None, "unknown method"),
        ([endpoint(path="shifts")], None, "path"),
        ([endpoint(path="/a b")], None, "path"),
        ([endpoint(response={"type": "object"})], None, "must name a component"),
        (["GET /shifts"], None, "not an object"),
        ([], None, "endpoints"),
        ([endpoint()], [component("bad name")], "component"),
        ([endpoint()], [{"name": "Shift", "schema": "text"}], "component"),
    ],
)
def test_contract_json_problems(endpoints: list, components, problem: str) -> None:
    got, _ = built(*endpoints, components=components)
    assert "openapi.yaml" not in got.files
    assert any(problem in p for found in got.problems.values() for p in found), got.problems


# --- the component cap, and all or nothing ------------------------------------------------

#: the 12 components of the contract reply that the cap of 10 refused, in its order
RUN5_NAMES = ["MemberList", "SignInRequest", "ToolCalendar", "BookToolRequest", "SurplusBoard",
              "PostSurplusRequest", "RentList", "RecordRentRequest", "Member", "Tool",
              "SurplusItem", "RentRecord"]  # fmt: skip
RUN5_REFS = {"RentList": "RentRecord", "SurplusBoard": "SurplusItem"}


def listing(of: str) -> dict:
    return {
        "type": "object",
        "properties": {"items": {"type": "array", "items": {"$ref": ref(of)}}},
    }


def twelve() -> list[dict]:
    return [component(n, listing(RUN5_REFS[n]) if n in RUN5_REFS else None) for n in RUN5_NAMES]


def numbered(count: int) -> list[dict]:
    return [component(), *[component(f"Part{i}") for i in range(count - 1)]]


def test_the_cap_is_a_setting_and_30_by_default() -> None:
    assert Settings.model_fields["survey_contract_max_components"].default == 30


def test_a_twelve_component_contract_is_saved_whole() -> None:
    got, doc = built(endpoint(response="RentList"), components=twelve())
    assert got.ok, got.problems
    assert len(doc["components"]["schemas"]) == 12
    assert set(got.files) == {"openapi.yaml"} | {
        f"schemas/{n.lower()}.schema.json" for n in RUN5_NAMES
    }


def test_30_components_pass_and_31_are_refused_whole() -> None:
    fits, _ = built(endpoint(), components=numbered(30))
    assert fits.ok and len(fits.files) == 31
    over, _ = built(endpoint(), components=numbered(31))
    assert over.files == {}
    assert over.problems == {
        "openapi.yaml": ["31 components; the limit is 30 (SURVEY_CONTRACT_MAX_COMPONENTS)"],
        "schemas/": ["not saved: the whole contract was rejected"],
    }


def test_the_cap_is_read_when_the_contract_is_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "survey_contract_max_components", 10)
    got, _ = built(endpoint(response="RentList"), components=twelve())
    assert got.files == {} and "12 components; the limit is 10" in got.problems["openapi.yaml"][0]


def test_repeated_names_are_merged_before_they_are_counted() -> None:
    got, _ = built(endpoint(), components=numbered(30) + [component("Part1"), component("part2")])
    assert got.ok and got.dropped == ["schema Part1", "schema part2"]


def test_one_bad_schema_file_rejects_the_whole_contract() -> None:
    bad = component("Odd", {"type": "banana"})
    got, _ = built(endpoint(), components=[component(), bad])
    assert got.files == {} and "schemas/odd.schema.json" in got.problems
    assert got.problems["schemas/"] == ["not saved: the whole contract was rejected"]


# --- dangling references --------------------------------------------------------------------


def test_the_files_the_last_run_saved_are_found_to_point_nowhere() -> None:
    """run5 saved the first ten of twelve schema files; two of them referred to the others."""
    items = lambda file: {"type": "array", "items": {"$ref": file}}
    saved = {
        f"schemas/{n.lower()}.schema.json": json.dumps(
            items(f"{RUN5_REFS[n].lower()}.schema.json") if n in RUN5_REFS else {"type": "object"}
        )
        for n in RUN5_NAMES[:10]
    }
    assert O.dangling_refs(saved) == [
        "schemas/rentlist.schema.json -> rentrecord.schema.json",
        "schemas/surplusboard.schema.json -> surplusitem.schema.json",
    ]
    got = O.checked_contract(dict(saved), {}, [])
    assert got.files == {} and not got.ok
    assert any("rentrecord.schema.json" in p for p in got.problems["openapi.yaml"])
    assert got.problems["schemas/"] == ["not saved: the whole contract was rejected"]


@pytest.mark.parametrize(
    ("target", "resolves"),
    [
        ("b.schema.json", True),
        ("b.schema.json#/properties/id", True),
        ("#/$defs/x", True),
        ("b.schema.json#/properties/nope", False),
        ("#/$defs/nope", False),
        ("c.schema.json", False),
        ("../openapi.yaml", False),
        ("http://example.com/b.schema.json", False),
        ("#anchor", False),
    ],
)
def test_how_references_in_a_schema_file_resolve(target: str, resolves: bool) -> None:
    files = {
        "schemas/a.schema.json": json.dumps({"$ref": target, "$defs": {"x": {}}}),
        "schemas/b.schema.json": json.dumps({"properties": {"id": {"type": "string"}}}),
    }
    assert (O.dangling_refs(files) == []) is resolves


def test_references_in_the_openapi_file_stay_inside_it() -> None:
    assert O.dangling_refs({"openapi.yaml": OPENAPI}) == []
    broken = OPENAPI.replace("#/components/schemas/Shift", "shift.schema.json")
    assert O.dangling_refs({"openapi.yaml": broken}) == ["openapi.yaml -> shift.schema.json"]


def test_a_reference_into_a_component_cannot_become_a_file_so_the_set_is_refused() -> None:
    # valid in openapi.yaml, but the schema file would point at "shift/properties/id.schema.json"
    shift = component("Shift", {"type": "object", "properties": {"id": {"type": "string"}}})
    deep = component("Note", {"type": "object", "properties": {"of": {"$ref": ref("Shift") + "/properties/id"}}})  # fmt: skip
    got, _ = built(endpoint(), components=[shift, deep])
    assert got.files == {}
    assert any("shift/properties/id.schema.json" in p for p in got.problems["openapi.yaml"])


@pytest.mark.parametrize(
    "wrapped",
    ["```json\n{}\n```", "Here it is:\n{}\nDone.", "=== FILE: contracts.json ===\n{}"],
)
def test_the_json_may_be_fenced_or_surrounded(wrapped: str) -> None:
    assert O.parse_contracts(wrapped.replace("{}", contract_json([endpoint()]))).ok


@pytest.mark.parametrize(
    ("reply", "problem"),
    [
        ("sorry", "not a JSON object"),
        ("=== FILE: openapi.yaml ===\na: [\n", "not a JSON object"),
        (
            '{"endpoints": [], "endpoints": [], "components": []}',
            "duplicate mapping key: endpoints",
        ),
        ('{"paths": {}}', "endpoints"),
        ("x" * 200_001, "too large"),
    ],
)
def test_replies_that_are_not_the_contract_object(reply: str, problem: str) -> None:
    got = O.parse_contracts(reply)
    assert got.files == {} and set(got.problems) == {"openapi.yaml", "schemas/"}
    assert any(problem in p for p in got.problems["openapi.yaml"]), got.problems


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
