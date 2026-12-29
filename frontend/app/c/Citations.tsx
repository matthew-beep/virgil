"use client";

import { useState } from "react";

import { useIconUrl } from "@/hooks/useIconUrl";
import type { Citation, DecisionStep, TurnStep } from "@/hooks/useChat";
import CopyButton from "@/components/ui/CopyButton";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/Popover";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/Tooltip";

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
      <TooltipProvider delay={150}>
        <ol>
          {citations.map((c) => {
            const site = host(c.url);
            return (
              <li key={c.n} id={`cite-${c.n}`}>
                <Tooltip>
                  <TooltipTrigger
                    render={
                      <a href={c.url} target="_blank" rel="noreferrer" aria-label={`${c.n}: ${c.title || site} (${site})`} />
                    }
                  >
                    <SiteIcon host={site} />
                  </TooltipTrigger>
                  <TooltipContent side="top" align="start" sideOffset={8} className="citation-tip-popup">
                    <span className="citation-tip-title">
                      <span className="citation-n">{c.n}</span>
                      {c.title || site}
                    </span>
                    <span className="citation-meta">
                      {site}
                      {c.date && ` · ${c.date}`}
                    </span>
                  </TooltipContent>
                </Tooltip>
              </li>
            );
          })}
        </ol>
      </TooltipProvider>
      <SourcesList citations={citations} />
    </section>
  );
}

// "N sources": hovering (or clicking, or Enter) opens every source as a list,
// site icon then the link, with a key to copy them all.
function SourcesList({ citations }: { citations: Citation[] }) {
  const label = `${citations.length} ${citations.length === 1 ? "source" : "sources"}`;
  const text = citations.map((c) => `${c.n}. ${c.title || host(c.url)}\n${c.url}`).join("\n\n");
  return (
    <Popover>
      <PopoverTrigger className="citations-count" openOnHover delay={120} closeDelay={150}>
        {label}
      </PopoverTrigger>
      <PopoverContent className="sources" side="top" align="start" sideOffset={8}>
        <div className="sources-head">
          <span className="sources-title">{label}</span>
          <CopyButton text={text} showIcon iconSize={13} unstyled className="sources-copy" />
        </div>
        <ol className="sources-list">
          {citations.map((c) => {
            const site = host(c.url);
            return (
              <li key={c.n}>
                <a href={c.url} target="_blank" rel="noreferrer" className="source">
                  <SiteIcon host={site} />
                  <span className="source-text">
                    <span className="source-title">{c.title || site}</span>
                    <span className="source-url">
                      {site}
                      {c.date && ` · ${c.date}`}
                    </span>
                  </span>
                  <span className="citation-n">{c.n}</span>
                </a>
              </li>
            );
          })}
        </ol>
      </PopoverContent>
    </Popover>
  );
}

// The site's icon, from the backend (app/api/icons.py), which only serves sites
// this user has cited. The site's first letter shows until it loads, and stays
// if there's none. Lazy: an old reply far up the page asks only once it's near.
function SiteIcon({ host }: { host: string }) {
  const src = useIconUrl(host);
  const [state, setState] = useState<"loading" | "loaded" | "none">("loading");
  return (
    <span className="site-icon" aria-hidden>
      {state !== "loaded" && host[0]}
      {state !== "none" && (
        <img
          src={src}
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
