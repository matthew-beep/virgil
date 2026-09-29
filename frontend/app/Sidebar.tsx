// Sidebar card from "Virgil Chat Variations" (2a/2c). Nav is visual only for now — Chat is
// the only view that exists — and there's no persistence, so the list only holds the live chat.

const NAV = [
  { icon: "◔", label: "Dashboard" },
  { icon: "✳", label: "Chat", active: true },
  { icon: "▤", label: "Documents" },
  { icon: "◎", label: "Research" },
  { icon: "▦", label: "Files" },
];

export default function Sidebar({
  chatTitle,
  model,
  onNewChat,
}: {
  chatTitle: string;
  model?: string;
  onNewChat: () => void;
}) {
  return (
    <aside className="card sidebar">
      <div className="sb-head">
        <span className="mark">V</span>
        <span className="wordmark">Virgil</span>
        <span className="sb-kbd">⌘K</span>
      </div>

      <div className="sb-new">
        <button type="button" className="sb-new-btn" onClick={onNewChat}>
          <span className="sb-plus">+</span>New chat
        </button>
      </div>

      <nav className="sb-nav">
        {NAV.map((n) => (
          <div key={n.label} className={n.active ? "sb-item active" : "sb-item"} aria-current={n.active ? "page" : undefined}>
            <span className="sb-icon">{n.icon}</span>
            {n.label}
          </div>
        ))}
      </nav>

      <div className="sb-convs">
        <div className="sb-group">Today</div>
        <div className="sb-conv active">{chatTitle}</div>
      </div>

      <div className="sb-foot">
        {/* Green once llama-server has answered /props — the model name is proof it's up. */}
        <span className={model ? "sb-dot ok" : "sb-dot"} />
        homelab
        {model && (
          <span className="sb-model" title={model}>
            {model}
          </span>
        )}
      </div>
    </aside>
  );
}
