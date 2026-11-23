"use client";

import { useState } from "react";

import { useApi } from "@/hooks/ApiProvider";
import type { Citation, DecisionStep, TurnStep } from "@/hooks/useChat";

import "./Citations.css";

// The pages an agent's findings cite, under the reply: a row of overlapping site
// icons. Hovering one (or tabbing to it) shows the page; clicking opens it.
// Built from the step data: the backend numbered each page as a tool read it and
// kept only the [n] that match one, so every link here is a page that was
// actually read and no model wrote it. docs/specs/agents/"Web Search Agent.md" §6.1.
export default function Citations({ citations }: { citations: Citation[] }) {
  if (!citations.length) return null;
  return (
    <section className="citations" aria-label="Sources">
      <ol>
        {citations.map((c) => {
          const site = host(c.url);
          return (
            <li key={c.n} id={`cite-${c.n}`}>
              <a href={c.url} target="_blank" rel="noreferrer" aria-label={`${c.n}: ${c.title || site} (${site})`}>
                <SiteIcon host={site} />
              </a>
              <span className="citation-tip" role="tooltip">
                <span className="citation-tip-title">
                  <span className="citation-n">{c.n}</span>
                  {c.title || site}
                </span>
                <span className="citation-meta">
                  {site}
                  {c.date && ` · ${c.date}`}
                </span>
              </span>
            </li>
          );
        })}
      </ol>
      <span className="citations-count">
        {citations.length} {citations.length === 1 ? "source" : "sources"}
      </span>
    </section>
  );
}

// The site's icon, from the backend (app/api/icons.py), which only serves sites
// this user has cited. The site's first letter shows until it loads, and stays
// if there's none. Lazy: an old reply far up the page asks only once it's near.
function SiteIcon({ host }: { host: string }) {
  const api = useApi();
  const [state, setState] = useState<"loading" | "loaded" | "none">("loading");
  return (
    <span className="site-icon" aria-hidden>
      {state !== "loaded" && host[0]}
      {state !== "none" && (
        <img
          src={api.url(`/api/icons/${encodeURIComponent(host)}`)}
          alt=""
          width={16}
          height={16}
          loading="lazy"
          data-state={state}
          onLoad={() => setState("loaded")}
          onError={() => setState("none")}
        />
      )}
    </span>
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
