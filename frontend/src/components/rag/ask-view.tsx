import Link from "next/link";
import { citationHref, type AskResult } from "@/api/rag";

/** One question and its result. Everything from the model or a document is plain text. */
export function Exchange({ question, result }: { question: string; result: AskResult }) {
  return (
    <div className="space-y-2 text-sm">
      <p className="font-medium">{question}</p>
      <p className="whitespace-pre-wrap break-words">{result.answer}</p>
      {result.demo && <p className="text-muted-foreground">Demo mode: canned text, not a real answer.</p>}
      {result.notes.map((n) => (
        <p key={n.file_id} className="break-words text-muted-foreground">{`Note: ${n.note}: ${n.file_name}. Only its first part was searched.`}</p>
      ))}
      {result.citations.length > 0 && (
        <ol className="space-y-1">
          {result.citations.map((c, i) => (
            <li key={`${c.chunk_id}-${i}`} className="border-l-2 pl-2 text-muted-foreground">
              <Link href={citationHref(c)} className="underline">{c.file_name}</Link>
              <span>{` (chunk ${c.chunk}, ${c.locator})`}</span>
              <q className="block break-words">{c.quote}</q>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
