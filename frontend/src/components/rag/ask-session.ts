/** What the panel keeps on screen, and when it must throw it away. One session belongs to one
 * workspace: the panel is remounted when the viewed workspace changes. Nothing is stored. */
import type { AskResult } from "@/api/rag";

export interface Turn {
  question: string;
  result: AskResult;
}

export interface Session {
  turns: Turn[];
  error: string;
  /** File ids of the workspace seen so far (listed or cited). */
  knownFiles: readonly string[];
}

export type SessionAction =
  | { type: "asked" }
  | { type: "answered"; turn: Turn }
  | { type: "failed"; status: number; message: string }
  | { type: "files"; ids: readonly string[] };

export const emptySession: Session = { turns: [], error: "", knownFiles: [] };

/** Statuses that mean "you may no longer see this" (or are no longer signed in). */
const LOST_ACCESS = [401, 403, 404];

export function sessionReducer(session: Session, action: SessionAction): Session {
  switch (action.type) {
    case "asked":
      return { ...session, error: "" };
    case "answered": {
      const earlier = action.turn.result.reason === "access_changed" ? [] : session.turns;
      const cited = [...action.turn.result.citations, ...action.turn.result.notes].map((c) => c.file_id);
      return {
        turns: [...earlier, action.turn],
        error: "",
        knownFiles: [...new Set([...session.knownFiles, ...cited])],
      };
    }
    case "failed":
      return { ...session, error: action.message, turns: LOST_ACCESS.includes(action.status) ? [] : session.turns };
    case "files": {
      const present = new Set(action.ids);
      const lost = session.knownFiles.some((id) => !present.has(id));
      return { ...session, knownFiles: action.ids, turns: lost ? [] : session.turns };
    }
  }
}
