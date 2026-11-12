import type { Citation, DecisionStep, TurnStep } from "@/hooks/useChat";

import "./Citations.css";

// The pages an agent's findings cite, under the reply. Built from the step data:
// the backend numbered each page as a tool read it and kept only the [n] that
// match one, so every link here is a page that was actually read and no model
// wrote it. docs/specs/agents/"Web Search Agent.md" §6.1.
export default function Citations({ citations }: { citations: Citation[] }) {
  if (!citations.length) return null;
  return (
    <section className="citations" aria-label="Sources">
      <h3>Sources</h3>
      <ol>
        {citations.map((c) => (
          <li key={c.n} id={`cite-${c.n}`}>
            <span className="citation-n">{c.n}</span>
            <a href={c.url} target="_blank" rel="noreferrer">
              {c.title || c.url}
            </a>
            <span className="citation-meta">
              {host(c.url)}
              {c.date && ` · ${c.date}`}
            </span>
          </li>
        ))}
      </ol>
    </section>
  );
}

// Every page cited this turn, once each, by number. Numbers are per turn, so two
// agents citing the same page share one.
export function citationsOf(steps: TurnStep[]): Citation[] {
  const byN = new Map<number, Citation>();
  for (const s of steps) {
    if (s.kind !== "decision") continue;
    for (const c of (s as DecisionStep).decision.citations ?? []) if (!byN.has(c.n)) byN.set(c.n, c);
  }
  return [...byN.values()].sort((a, b) => a.n - b.n);
}

function host(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}
