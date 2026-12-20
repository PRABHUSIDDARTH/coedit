import { placeholders, type LayoutId } from "./slide-layouts";
import type { DeckContent } from "./slides";

/** Starter decks offered when creating slides. Our own copy and no images, so nothing to license. */
export interface SlideTemplate { id: string; name: string; description: string; content: () => DeckContent | null } // null = Blank

/** A slide of a layout with its placeholders filled in, in the layout's order. */
const slide = (layout: LayoutId, ...texts: string[]) => ({
  bg: "theme:bg", notes: "", layout,
  elements: placeholders(layout).map((p, i) => ({ ...p, text: texts[i] ?? "" })),
});

const deck = (theme: string, ...slides: ReturnType<typeof slide>[]): DeckContent => ({ theme, slides });

export const TEMPLATES: SlideTemplate[] = [
  { id: "blank", name: "Blank", description: "One empty slide in the classic theme", content: () => null },
  {
    id: "pitch", name: "Pitch", description: "Problem, solution, traction and the ask",
    content: () => deck("bold",
      slide("title", "Your product name", "One line on what it does and for whom"),
      slide("title-content", "The problem", "• Who has it, and how often\n• What it costs them today\n• Why the usual fixes fall short"),
      slide("two-columns", "How it works", "Before\n• Three tools\n• Copy and paste between them", "After\n• One place\n• Everyone edits together"),
      slide("title-content", "Traction", "• Users or pilots so far\n• Growth over the last quarter\n• A quote from a customer"),
      slide("section", "The ask", "What you need, and what it lets you do next"),
    ),
  },
  {
    id: "project-update", name: "Project update", description: "Status, progress, risks and next steps",
    content: () => deck("midnight",
      slide("title", "Project update", "Team name · week of …"),
      slide("title-content", "Where we are", "• Overall status: on track\n• Done since last update\n• Decisions made"),
      slide("two-columns", "Risks and help needed", "Risks\n• What could slip, and why", "Help needed\n• Who, by when"),
      slide("title-content", "Next two weeks", "• Milestone one\n• Milestone two\n• Owner for each"),
    ),
  },
  {
    id: "lesson", name: "Lesson", description: "Goals, explanation, practice and recap",
    content: () => deck("forest",
      slide("title", "Lesson title", "Course · session number"),
      slide("title-content", "By the end you can", "• First learning goal\n• Second learning goal\n• Third learning goal"),
      slide("title-content", "Key idea", "Explain the idea in two or three plain sentences, then give one example."),
      slide("title-content", "Try it", "A short exercise to do in pairs, with the time it should take."),
      slide("section", "Recap", "Three things to remember"),
    ),
  },
  {
    id: "report", name: "Report", description: "Summary, findings and recommendations",
    content: () => deck("paper",
      slide("title", "Report title", "Prepared by … · date"),
      slide("title-content", "Summary", "The main finding in one sentence, and what it means for the reader."),
      slide("two-columns", "Findings", "What we measured\n• Metric and method", "What we found\n• Result and how sure we are"),
      slide("title-content", "Recommendations", "1. First recommendation\n2. Second recommendation\n3. What to decide now"),
    ),
  },
  {
    id: "portfolio", name: "Portfolio", description: "About you, selected work and contact",
    content: () => deck("sunrise",
      slide("title", "Your name", "What you make, in a few words"),
      slide("title-content", "About me", "Two or three sentences on your background and what you care about."),
      slide("two-columns", "Selected work", "Project one\nThe brief, your part, the result", "Project two\nThe brief, your part, the result"),
      slide("section", "Let's talk", "email@example.com · your website"),
    ),
  },
];
