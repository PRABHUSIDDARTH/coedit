import { AskPanel } from "@/components/rag/ask-panel";

/** Adds the workspace question panel to every signed-in page without changing those pages. */
export default function AppTemplate({ children }: { children: React.ReactNode }) {
  return (
    <>
      {children}
      <AskPanel />
    </>
  );
}
