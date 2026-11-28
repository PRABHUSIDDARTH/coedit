import { Editor } from "@tiptap/core";
import { Table, TableCell, TableHeader, TableRow } from "@tiptap/extension-table";
import StarterKit from "@tiptap/starter-kit";
import { describe, expect, it, vi } from "vitest";
import type { FixChange } from "@/api/fix";
import { Comment } from "@/components/editors/doc/extensions";
import { acceptAll, acceptOne, openItems, reject, skippedText, textMap, toItems } from "./fix";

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
  return toItems(pairs.map(([a, b], i) => change(text, a, b, `c${i + 1}`)));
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
    ["the words themselves were changed", (e: Editor) => type(e, 6, "x")],
    ["text was typed before them", (e: Editor) => type(e, 1, "Well. ")],
    ["the same words now appear twice", (e: Editor) => type(e, textMap(e.state.doc).text.length + 1, " recieve")],
    ["they were deleted", (e: Editor) => e.commands.command(({ tr }) => { tr.delete(4, 11); return true; })],
  ])("skips a stale suggestion: %s", (_why, edit) => {
    const editor = makeEditor(p(t("We recieve notes.")));
    const items = itemsFor(editor, ["recieve", "receive"]);
    edit(editor);
    const before = textOf(editor);
    const chain = vi.spyOn(editor, "chain");
    const result = acceptOne(editor, items, "c1");
    expect(result.skipped).toBe(1);
    expect(result.items[0].decision).toBe("skipped");
    expect(chain).not.toHaveBeenCalled();
    expect(textOf(editor)).toBe(before);
  });

  it("still applies when only text after the suggestion changed", () => {
    const editor = makeEditor(p(t("We recieve notes.")));
    const items = itemsFor(editor, ["recieve", "receive"]);
    type(editor, 17, " now");
    expect(acceptOne(editor, items, "c1").skipped).toBe(0);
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
      ...toItems([{ id: "c4", original: "teh", replacement: "the", reason: "typo", position: null, status: "ambiguous" }]),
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

  it("words the skip notice", () => {
    expect(skippedText(0)).toBe("");
    expect(skippedText(1)).toBe("1 suggestion was skipped: the text has changed since it was suggested. Check again for fresh suggestions.");
    expect(skippedText(2)).toMatch(/^2 suggestions were skipped: /);
  });
});
