import type { ReactNode } from "react";

export type Icon = "decision" | "agent" | "repo" | "services" | "reply" | "summary" | "llm" | "tool" | "ask";

// Stroke icons, one per kind (canvas boards G10, G11): decision a branch, the
// web agent a globe, the GitHub agent brackets, the services agent a pulse, a
// model step a spark, a tool a wrench, the reply a bubble, a summary lines, a
// question to you a question mark. Home's rows and the Details timeline use them.
const PATHS: Record<Icon, ReactNode> = {
  decision: (
    <>
      <circle cx="6" cy="5" r="2" />
      <circle cx="6" cy="19" r="2" />
      <circle cx="18" cy="8" r="2" />
      <path d="M6 7v10M18 10c0 4.5-5 5-12 7" />
    </>
  ),
  agent: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <path d="M3.5 12h17M12 3.5c2.8 2.6 2.8 14.4 0 17M12 3.5c-2.8 2.6-2.8 14.4 0 17" />
    </>
  ),
  repo: <path d="M8 7l-5 5 5 5M16 7l5 5-5 5" />,
  services: <path d="M3 12h4l2.5-6 5 12 2.5-6h4" />,
  llm: <path d="M12 3l2.2 6.8L21 12l-6.8 2.2L12 21l-2.2-6.8L3 12l6.8-2.2z" />,
  tool: <path d="M14.7 6.3a4 4 0 0 0-5.4 5.2L3.5 17.3l3.2 3.2 5.8-5.8a4 4 0 0 0 5.2-5.4l-2.6 2.6-2.4-.6-.6-2.4z" />,
  reply: <path d="M20 11.5a7.5 7.5 0 0 1-10.9 6.7L4.5 19.5l1.3-4.2A7.5 7.5 0 1 1 20 11.5z" />,
  summary: <path d="M5 7h14M5 12h14M5 17h9" />,
  ask: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <path d="M9.6 9.5a2.5 2.5 0 1 1 3.4 2.3c-.6.3-1 .8-1 1.5v.4M12 16.8v.2" />
    </>
  ),
};

export default function KindIcon({ icon, size = 11 }: { icon: Icon; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {PATHS[icon]}
    </svg>
  );
}

// An agent stage's icon, by the agent.
export function agentIcon(name: string): Icon {
  if (name === "github_agent") return "repo";
  if (name === "services_agent") return "services";
  return "agent";
}
