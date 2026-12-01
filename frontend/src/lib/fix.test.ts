import { Editor } from "@tiptap/core";
import { Table, TableCell, TableHeader, TableRow } from "@tiptap/extension-table";
import StarterKit from "@tiptap/starter-kit";
import { describe, expect, it, vi } from "vitest";
import type { FixChange } from "@/api/fix";
import { Comment } from "@/components/editors/doc/extensions";
import { acceptAll, acceptOne, openItems, outcomeText, reject, staleReply, textMap, toItems } from "./fix";

type Node = Record<string, unknown>;
const t = (text: string, ...marks: Node[]): Node => ({ type: "text", text, ...(marks.length ? { marks } : {}) });
const p = (...content: Node[]): Node => ({ type: "paragraph", content });

/** A real TipTap editor without a view: commands and transactions work as in the app. */
const makeEditor = (...content: Node[]) =>
  new Editor({ element: null, extensions: [StarterKit, Table, TableRow, TableHeader, TableCell, Comment], content: { type: "doc", content } });

const change = (text: string, original: string, replacement: string, id = "c1"): FixChange => {
  const start = text.indexOf(original);
  return { id, original, replacement, reason: "typo", position: { start, end: start + original.length }, status: "ok" };
};
const itemsFor = (editor: Editor, ...pairs: [string, string][]) => {
  const { text } = textMap(editor.state.doc);
  return toItems(pairs.map(([a, b], i) => change(text, a, b, `c${i + 1}`)), text);
};
const textOf = (editor: Editor) => textMap(editor.state.doc).text;
/** What another person typing would do. */
const type = (editor: Editor, at: number, text: string) => editor.commands.command(({ tr }) => { tr.insertText(text, at); return true; });

describe("textMap", () => {
  it("gives one line per block, including lists, tables and hard breaks", () => {
    const editor = makeEditor(
      { type: "heading", attrs: { level: 1 }, content: [t("Title")] },
      { type: "bulletList", content: [{ type: "listItem", content: [p(t("one"))] }, { type: "listItem", content: [p(t("two"))] }] },
      p(),
      p(t("a"), { type: "hardBreak" }, t("b "), t("bold", { type: "bold" }), t(" end")),
      { type: "table", content: [{ type: "tableRow", content: [{ type: "tableCell", content: [p(t("cell"))] }] }] },
    );
    const map = textMap(editor.state.doc);
    expect(map.text).toBe("Title\none\ntwo\n\na\nb bold end\ncell");
    expect(map.positions).toHaveLength(map.text.length);
    for (let i = 0; i < map.text.length; i++) {
      if (map.text[i] === "\n") expect(map.positions[i]).toBe(-1);
      else expect(editor.state.doc.textBetween(map.positions[i], map.positions[i] + 1)).toBe(map.text[i]);
    }
  });

  it("is empty for an empty document", () => {
    expect(textMap(makeEditor(p()).state.doc).text).toBe("");
  });
});

describe("accepting", () => {
  it("goes through the editor's own command chain, like typing", () => {
    const editor = makeEditor(p(t("We recieve notes.")));
    const chain = vi.spyOn(editor, "chain");
    const seen: boolean[] = [];
    editor.on("transaction", ({ transaction }) => seen.push(transaction.docChanged));
    const result = acceptOne(editor, itemsFor(editor, ["recieve", "receive"]), "c1");
    expect(chain).toHaveBeenCalledTimes(1);
    expect(seen).toEqual([true]);
    expect(textOf(editor)).toBe("We receive notes.");
    expect(result.items[0].decision).toBe("accepted");
    expect(result.skipped).toBe(0);
  });

  it.each([
    ["We recieve notes.", "recieve", "receive"],
    ["The meetting starts.", "meetting", "meeting"],
    ["It are here.", "are", "is"],
    ["Send it to team.", "to team", "to the team"],
    ["A very very long day.", "very very", "very"],
    ["Hello world", "Hello world", "Hello, world!"],
    ["Remove this word now.", " word", ""],
    ["Add a stop", "stop", "stop."],
    ["Smile \u{1F600} here", "\u{1F600}", "\u{1F601}"],
  ])("turns %j with %j -> %j into exactly that", (text, original, replacement) => {
    const editor = makeEditor(p(t(text)));
    acceptOne(editor, itemsFor(editor, [original, replacement]), "c1");
    expect(textOf(editor)).toBe(text.replace(original, replacement));
  });

  it("keeps formatting and comments on the characters that did not change", () => {
    const editor = makeEditor(p(t("The "), t("meetting", { type: "bold" }, { type: "comment", attrs: { id: "k" } }), t(" is on.")));
    acceptOne(editor, itemsFor(editor, ["The meetting is", "The meeting is"]), "c1");
    expect(editor.getJSON().content?.[0].content).toEqual([
      t("The "),
      { type: "text", text: "meeting", marks: [{ type: "bold" }, { type: "comment", attrs: { id: "k" } }] },
      t(" is on."),
    ]);
  });

  it("writes model text as text, never as markup", () => {
    const editor = makeEditor(p(t("Say teh word.")));
    acceptOne(editor, itemsFor(editor, ["teh", "<b>the</b>"]), "c1");
    expect(textOf(editor)).toBe("Say <b>the</b> word.");
  });

  it("moves later suggestions along when an earlier one changes the length", () => {
    const editor = makeEditor(p(t("A meetting.")), p(t("We recieve it.")));
    let items = itemsFor(editor, ["meetting", "meeting"], ["recieve", "receive"]);
    items = acceptOne(editor, items, "c1").items;
    const second = acceptOne(editor, items, "c2");
    expect(second.skipped).toBe(0);
    expect(textOf(editor)).toBe("A meeting.\nWe receive it.");
  });

  it.each([
    ["another person typed before them", (e: Editor) => type(e, 1, "Well. "), "Well. We receive notes."],
    ["text was added after them", (e: Editor) => type(e, 17, " now"), "We receive notes now."],
    ["the same word was typed again elsewhere", (e: Editor) => type(e, textMap(e.state.doc).text.length + 1, " Do not recieve it."), "We receive notes. Do not recieve it."],
  ])("re-anchors on the current text when %s", (_why, edit, expected) => {
    const editor = makeEditor(p(t("We recieve notes.")));
    const items = itemsFor(editor, ["recieve", "receive"]);
    edit(editor);
    const result = acceptOne(editor, items, "c1");
    expect(result.skipped).toBe(0);
    expect(textOf(editor)).toBe(expected);
  });

  it.each([
    ["the words themselves were changed", (e: Editor) => type(e, 6, "x"), "gone"],
    ["they were deleted", (e: Editor) => e.commands.command(({ tr }) => { tr.delete(4, 11); return true; }), "gone"],
    ["they only survive inside a longer word", (e: Editor) => type(e, 11, "d"), "gone"],
    ["everything around them was rewritten", (e: Editor) => e.commands.command(({ tr }) => { tr.insertText("To recieve a parcel, sign", 1, e.state.doc.content.size - 1); return true; }), "unclear"],
  ])("refuses safely when %s", (_why, edit, reason) => {
    const editor = makeEditor(p(t("We recieve notes.")));
    const items = itemsFor(editor, ["recieve", "receive"]);
    edit(editor);
    const before = textOf(editor);
    const chain = vi.spyOn(editor, "chain");
    const result = acceptOne(editor, items, "c1");
    expect(result.skipped).toBe(1);
    expect(result.why).toEqual([reason]);
    expect(result.items[0].decision).toBe("skipped");
    expect(chain).not.toHaveBeenCalled();
    expect(textOf(editor)).toBe(before);
  });

  it('accepts "are" when "spare" is in the same sentence', () => {
    const text = "Each of the spare chairs are stacked by the door.";
    const editor = makeEditor(p(t(text)));
    const start = text.indexOf(" are ") + 1;
    const items = toItems([{ id: "c1", original: "are", replacement: "is", reason: "agreement", position: { start, end: start + 3 }, status: "ok" }], text);
    expect(acceptOne(editor, items, "c1").skipped).toBe(0);
    expect(textOf(editor)).toBe("Each of the spare chairs is stacked by the door.");
  });

  it("applies the chosen one of two identical words", () => {
    const text = "Please close teh gate. We saw teh end.";
    const editor = makeEditor(p(t(text)));
    const start = text.lastIndexOf("teh");
    const items = toItems([{ id: "c1", original: "teh", replacement: "the", reason: "typo", position: { start, end: start + 3 }, status: "ok" }], text);
    type(editor, 1, "Also: ");
    expect(acceptOne(editor, items, "c1").skipped).toBe(0);
    expect(textOf(editor)).toBe("Also: Please close teh gate. We saw the end.");
  });

  it("keeps close neighbours acceptable after accepting one of them", () => {
    const editor = makeEditor(p(t("A teh recieve adress.")));
    let items = itemsFor(editor, ["teh", "the"], ["recieve", "receive"], ["adress", "address"]);
    for (const id of ["c2", "c1", "c3"]) {
      const result = acceptOne(editor, items, id);
      expect(result.skipped, id).toBe(0);
      items = result.items;
    }
    expect(textOf(editor)).toBe("A the receive address.");
  });

  it("drops a late reply when the document changed while it was being checked", () => {
    expect(staleReply("We recieve notes.", "We recieve notes.")).toBeNull();
    expect(staleReply("We recieve notes.", "We recieve notes. More.")).toBe("The document changed while it was being checked, so the suggestions were dropped. Check again.");
  });

  it("does nothing in a view-only editor", () => {
    const editor = makeEditor(p(t("We recieve notes.")));
    const items = itemsFor(editor, ["recieve", "receive"]);
    editor.setEditable(false);
    expect(acceptOne(editor, items, "c1").skipped).toBe(1);
    expect(textOf(editor)).toBe("We recieve notes.");
  });

  it("accepts all that can be placed, skips ambiguous ones and reports overlaps", () => {
    const editor = makeEditor(p(t("A meetting we recieve. teh teh")));
    const items = [
      ...itemsFor(editor, ["meetting", "meeting"], ["recieve", "receive"], ["we recieve", "we got"]),
      ...toItems([{ id: "c4", original: "teh", replacement: "the", reason: "typo", position: null, status: "ambiguous" }], textOf(editor)),
    ];
    const result = acceptAll(editor, items);
    // "recieve" lies inside "we recieve": whichever starts later wins, the other is skipped
    expect(textOf(editor)).toBe("A meeting we receive. teh teh");
    expect(result.items.map((i) => i.decision)).toEqual(["accepted", "accepted", "skipped", "open"]);
    expect(result.skipped).toBe(1);
    expect(openItems(result.items).map((i) => i.id)).toEqual(["c4"]);
  });

  it("rejects without touching the document", () => {
    const editor = makeEditor(p(t("We recieve notes.")));
    const chain = vi.spyOn(editor, "chain");
    expect(reject(itemsFor(editor, ["recieve", "receive"]), "c1")[0].decision).toBe("rejected");
    expect(chain).not.toHaveBeenCalled();
  });

  it("says why something was not applied", () => {
    expect(outcomeText([])).toBe("");
    expect(outcomeText(["gone"])).toBe("1 suggestion was not applied: its text is no longer in the document. Check again for fresh suggestions.");
    expect(outcomeText(["unclear", "unclear"])).toBe("2 suggestions were not applied: the document changed around them, so it is not clear which text was meant. Check again for fresh suggestions.");
    expect(outcomeText(["overlap"])).toMatch(/overlaps a change you just accepted/);
    expect(outcomeText(["readonly"])).toMatch(/you can no longer edit/);
    expect(outcomeText(["gone", "unclear"]).split(". Check")[0]).toContain("no longer in the document");
  });
});
