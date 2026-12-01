"""The eval data format, and the checks that need no model. See the top of eval.txt."""

import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent


def parse(path: Path) -> list[dict]:
    """[{name, files: [{name, kind, lines, comments}], answerable: [{q, file, gold}],
    near: [question], unrelated: [question]}]"""
    workspaces: list[dict] = []
    file: dict | None = None
    bucket: str | None = None
    for number, raw in enumerate(path.read_text().splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("# "):
            continue
        if line.startswith("= "):
            workspaces.append(
                {"name": line[2:], "files": [], "answerable": [], "near": [], "unrelated": []}
            )
            file = bucket = None
        elif match := re.fullmatch(r"## (doc|sheet): (.+)", line):
            file = {"kind": match[1], "name": match[2], "lines": [], "comments": []}
            workspaces[-1]["files"].append(file)
            bucket = None
        elif match := re.fullmatch(r"## unanswerable (near|unrelated)", line):
            file, bucket = None, match[1]
        elif line.startswith("- ") and bucket:
            workspaces[-1][bucket].append(line[2:])
        elif line.startswith("? ") and file:
            question, _, gold = line[2:].partition(" | ")
            if not gold:
                raise ValueError(f"{path.name}:{number}: a question needs a gold phrase")
            workspaces[-1]["answerable"].append({"q": question, "file": file["name"], "gold": gold})
        elif line.startswith("! ") and file and file["kind"] == "doc":
            file["comments"].append(line[2:])
        elif file and not line.startswith(("#", "?", "-", "!", "=")):
            file["lines"].append(line)
        else:
            raise ValueError(f"{path.name}:{number}: unexpected line")
    return workspaces


def state(file: dict) -> bytes:
    """The file as the sync server would store it."""
    from pycrdt import Array, Doc, Map, XmlElement, XmlFragment, XmlText

    doc = Doc()
    if file["kind"] == "sheet":
        cells = doc.get("cells", type=Map)
        for row, line in enumerate(file["lines"], start=1):
            for column, value in enumerate(line.split(";")):
                cells[f"{chr(ord('A') + column)}{row}"] = value
    else:
        fragment = doc.get("default", type=XmlFragment)
        for text in file["lines"]:
            fragment.children.append(XmlElement("paragraph", contents=[XmlText(text)]))
    comments = doc.get("comments", type=Array)
    for number, text in enumerate(file["comments"]):
        comments.append(Map({"id": f"c{number}", "author": "Member", "text": text}))
    return doc.get_update()


def chunks_of(file: dict) -> list:
    from app.rag.chunk import chunk_segments
    from app.rag.extract import doc_segments, sheet_segments

    # as the indexer does it (comments exist on documents only)
    extract = sheet_segments if file["kind"] == "sheet" else doc_segments
    return chunk_segments(extract(state(file)))


def is_gold(content: str, gold: str) -> bool:
    return gold.casefold() in content.casefold()


def questions_of(workspaces: list[dict]) -> list[str]:
    return [
        question
        for w in workspaces
        for question in [a["q"] for a in w["answerable"]] + w["near"] + w["unrelated"]
    ]


def v1_questions() -> tuple[list[str], list[str]]:
    """(questions, workspace names) of the first eval, calibration included."""
    questions, names = [], []
    for name in ("questions.json", "calibration.json"):
        for w in json.loads((HERE / "v1" / name).read_text())["workspaces"]:
            names.append(w["name"])
            questions += [a["q"] for a in w["answerable"]] + w["unanswerable"]
    return questions, names


def _words(question: str) -> frozenset[str]:
    return frozenset(re.findall(r"[a-z0-9]+", question.lower()))


def reused(sets: dict[str, list[str]]) -> list[tuple[str, str, str, str]]:
    """Pairs of questions that are the same or nearly (80% of words shared), within or across
    the named sets, except within the first eval."""
    seen: list[tuple[str, str, frozenset[str]]] = []
    found = []
    for set_name, questions in sets.items():
        for question in questions:
            words = _words(question)
            for other_set, other, other_words in seen:
                if set_name == other_set == "eval1":
                    continue
                if len(words & other_words) >= 0.8 * len(words | other_words):
                    found.append((set_name, question, other_set, other))
            seen.append((set_name, question, words))
    return found


def check(paths: list[Path], min_chunks: dict[str, int] | None = None) -> None:
    """Gold phrases are unique, no question repeats (eval 1, eval 2 and `paths`), and each
    workspace of a file named in `min_chunks` has at least that many chunks."""
    old_questions, old_names = v1_questions()
    second = parse(HERE / "v2" / "eval.txt")
    sets = {"eval1": old_questions, "eval2": questions_of(second)}
    names = list(old_names) + [w["name"] for w in second]
    for path in paths:
        workspaces = parse(path)
        sets[path.stem if path.stem != "eval" else "eval3"] = questions_of(workspaces)
        names += [w["name"] for w in workspaces]
        sizes, answerable, unanswerable = [], 0, 0
        for w in workspaces:
            files = {f["name"]: chunks_of(f) for f in w["files"]}
            if len(files) != len(w["files"]):
                raise SystemExit(f"{path.name}: two files of {w['name']} share a name")
            sizes.append(sum(map(len, files.values())))
            for item in w["answerable"]:
                matching = [c for c in files[item["file"]] if is_gold(c.text, item["gold"])]
                if len(matching) != 1:
                    raise SystemExit(f"{path.name}: {len(matching)} chunks match {item['gold']!r}")
            answerable += len(w["answerable"])
            unanswerable += len(w["near"]) + len(w["unrelated"])
        print(
            f"{path.name}: {len(workspaces)} workspaces, chunks per workspace {sizes}, "
            f"{answerable} answerable + {unanswerable} unanswerable = "
            f"{answerable + unanswerable} questions"
        )
        if min(sizes) < (min_chunks or {}).get(path.name, 0):
            raise SystemExit(
                f"{path.name}: a workspace has fewer than {min_chunks[path.name]} chunks"
            )
    if len(set(names)) != len(names):
        raise SystemExit("a workspace name is used twice")
    if repeats := reused(sets):
        raise SystemExit("reused questions:\n" + "\n".join(map(str, repeats)))
    print("no question is repeated, within or across eval 1, eval 2 and these files")
