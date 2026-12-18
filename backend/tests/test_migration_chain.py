"""One straight line of migrations. A merge or rebase that brings in a second revision with the
same id, or a second head, fails here. No id is pinned, so renumbering does not break it."""

import re
from pathlib import Path

VERSIONS = Path(__file__).resolve().parents[1] / "alembic" / "versions"


def revisions() -> list[tuple[str, str, str | None]]:
    out = []
    for path in sorted(VERSIONS.glob("*.py")):
        text = path.read_text()
        ids = {
            name: re.search(rf'^{name}(?::[^=]*)? = (?:"([^"]+)"|None)', text, re.MULTILINE)
            for name in ("revision", "down_revision")
        }
        assert ids["revision"] and ids["down_revision"], path.name
        out.append((path.name, ids["revision"][1], ids["down_revision"][1]))
    return out


def test_ids_are_unique_and_form_one_line() -> None:
    found = revisions()
    ids = [revision for _, revision, _ in found]
    assert len(set(ids)) == len(ids), "two migrations share a revision id"
    downs = [down for _, _, down in found]
    assert downs.count(None) == 1 and len(set(downs)) == len(downs), "the chain branches"
    assert [r for r in ids if r not in downs] == [ids[-1]], "there is not exactly one head"
    assert set(downs) - {None} <= set(ids), "a down_revision names no migration"
