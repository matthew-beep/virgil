import type { DecisionStep, Excerpt, TurnStep } from "@/hooks/useChat";

import "./CodeExcerpts.css";

// The code an agent's findings cite, under the reply. Rendered from the step
// data, which the backend copied from what GitHub returned: no model retypes it,
// so what's shown is what's in the repo. The reply refers to these by path and
// line numbers instead of reprinting them. docs/specs/agents/"GitHub Agent.md" §5.1.
export default function CodeExcerpts({ steps }: { steps: TurnStep[] }) {
  const excerpts = steps.flatMap((s) =>
    s.kind === "decision" ? ((s as DecisionStep).decision.excerpts ?? []) : [],
  );
  if (!excerpts.length) return null;
  return (
    <div className="excerpts">
      {excerpts.map((e, i) => (
        <ExcerptBlock key={i} excerpt={e} />
      ))}
    </div>
  );
}

function ExcerptBlock({ excerpt: e }: { excerpt: Excerpt }) {
  const lines = e.code.split("\n");
  const width = String(e.end).length;
  // "default branch" isn't a ref GitHub's URLs take; HEAD is.
  const ref = e.ref === "default branch" ? "HEAD" : e.ref;
  const href = `https://github.com/${e.repo}/blob/${encodeURIComponent(ref)}/${e.path.split("/").map(encodeURIComponent).join("/")}#L${e.start}-L${e.end}`;
  return (
    <figure className="excerpt">
      <figcaption>
        <a href={href} target="_blank" rel="noreferrer">
          {e.path}
        </a>
        <span>
          {e.start === e.end ? `line ${e.start}` : `lines ${e.start}–${e.end}`}
          {e.cut && " · cut short"}
        </span>
      </figcaption>
      <pre>
        <code>
          {lines.map((line, i) => (
            <span key={i} className="excerpt-line">
              <span className="excerpt-n" aria-hidden="true">
                {String(e.start + i).padStart(width)}
              </span>
              {line || " "}
              {"\n"}
            </span>
          ))}
        </code>
      </pre>
    </figure>
  );
}
