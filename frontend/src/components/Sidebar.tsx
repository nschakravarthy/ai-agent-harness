import type { Thread } from "../types";
import BotMark from "./BotMark";
import { CloseIcon, LogoutIcon, PlusIcon } from "./Icons";

interface Props {
  email: string;
  threads: Thread[];
  activeId: string | null;
  onNewChat: () => void;
  onSelect: (id: string) => void;
  onDelete: (id: string) => void;
  onLogout: () => void;
}

function groupLabel(ts: number): string {
  const day = 86_400_000;
  const startOfToday = new Date().setHours(0, 0, 0, 0);
  if (ts >= startOfToday) return "Today";
  if (ts >= startOfToday - day) return "Yesterday";
  if (ts >= startOfToday - 7 * day) return "Previous 7 days";
  return "Older";
}

export default function Sidebar({
  email,
  threads,
  activeId,
  onNewChat,
  onSelect,
  onDelete,
  onLogout,
}: Props) {
  const groups: { label: string; items: Thread[] }[] = [];
  for (const t of threads) {
    const label = groupLabel(t.updatedAt);
    const last = groups[groups.length - 1];
    if (last?.label === label) last.items.push(t);
    else groups.push({ label, items: [t] });
  }

  return (
    <aside className="sidebar">
      <div className="sidebar-top">
        <div className="brand">
          <BotMark size={34} />
          <span>Otto</span>
        </div>
        <button className="btn-new" onClick={onNewChat}>
          <PlusIcon /> New chat
        </button>
      </div>

      <nav className="thread-list" aria-label="Previous chats">
        {threads.length === 0 && <p className="muted empty">No chats yet.</p>}
        {groups.map((g) => (
          <section key={g.label}>
            <h2 className="group-label">{g.label}</h2>
            <ul>
              {g.items.map((t) => (
                <li key={t.id} className={t.id === activeId ? "active" : ""}>
                  <button className="thread" onClick={() => onSelect(t.id)} title={t.title}>
                    {t.title}
                  </button>
                  <button
                    className="thread-delete"
                    aria-label={`Delete "${t.title}"`}
                    title="Delete chat"
                    onClick={() => onDelete(t.id)}
                  >
                    <CloseIcon />
                  </button>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </nav>

      <div className="sidebar-bottom">
        <span className="avatar user-avatar" aria-hidden>
          {email.trim().charAt(0).toUpperCase() || "?"}
        </span>
        <span className="user-email" title={email}>
          {email}
        </span>
        <button className="btn-round sm" onClick={onLogout} aria-label="Log out" title="Log out">
          <LogoutIcon />
        </button>
      </div>
    </aside>
  );
}
