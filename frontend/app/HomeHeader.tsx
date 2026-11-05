"use client";

import { useEffect, useState } from "react";

import { useConversations } from "@/hooks/useConversations";

import { useServiceStatuses } from "./HealthStatus";
import Rise from "./Rise";

// Home's title, today's date, and one status line.
export default function HomeHeader() {
  const count = useConversations().data?.length;
  const services = useServiceStatuses();
  const ok = services.filter((s) => s.status === "ok").length;

  // The browser's clock, so it's read after mount rather than on the server.
  const [today, setToday] = useState(" ");
  useEffect(() => {
    const now = new Date();
    const date = now.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
    const time = now.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", hour12: false });
    setToday(`${date} · ${time}`);
  }, []);

  return (
    <Rise className="screen-head">
      <div className="screen-head-text">
        <span className="meta">{today}</span>
        <h1 className="screen-title">Home</h1>
      </div>
      <span className="status-line">
        {count !== undefined && `${count} ${count === 1 ? "CONVERSATION" : "CONVERSATIONS"} · `}
        {ok} OF {services.length} SERVICES OK
      </span>
    </Rise>
  );
}
