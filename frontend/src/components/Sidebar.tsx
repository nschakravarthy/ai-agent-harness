import { useEffect, useRef, useState } from "react";
import type { DragEvent, KeyboardEvent } from "react";
import type { Folder, Thread } from "../types";
import BotMark from "./BotMark";
import {
  ChevronIcon,
  FolderIcon,
  FolderPlusIcon,
  InboxIcon,
  LogoutIcon,
  MoreIcon,
  PencilIcon,
  PlusIcon,
  TrashIcon,
} from "./Icons";

interface Props {
  email: string;
  threads: Thread[];
  folders: Folder[];
  activeId: string | null;
  onNewChat: () => void;
  onSelect: (id: string) => void;
  onLogout: () => void;
  onCreateFolder: (name: string) => string;
  onRenameFolder: (id: string, name: string) => void;
  onDeleteFolder: (id: string) => void;
  onMoveThread: (threadId: string, folderId: string | null) => void;
  onDeleteThread: (id: string) => void;
}

/** Which row's ⋯ menu is open. */
type OpenMenu = { kind: "thread" | "folder"; id: string } | null;

/** "main" is the unfiled list; anything else is a folder id. */
type DropTarget = string | "main" | null;

const DRAG_TYPE = "application/x-otto-thread";

function groupLabel(ts: number): string {
  const day = 86_400_000;
  const startOfToday = new Date().setHours(0, 0, 0, 0);
  if (ts >= startOfToday) return "Today";
  if (ts >= startOfToday - day) return "Yesterday";
  if (ts >= startOfToday - 7 * day) return "Previous 7 days";
  return "Older";
}

function byDate(threads: Thread[]) {
  const groups: { label: string; items: Thread[] }[] = [];
  for (const t of threads) {
    const label = groupLabel(t.updatedAt);
    const last = groups[groups.length - 1];
    if (last?.label === label) last.items.push(t);
    else groups.push({ label, items: [t] });
  }
  return groups;
}

export default function Sidebar({
  email,
  threads,
  folders,
  activeId,
  onNewChat,
  onSelect,
  onLogout,
  onCreateFolder,
  onRenameFolder,
  onDeleteFolder,
  onMoveThread,
  onDeleteThread,
}: Props) {
  const [menu, setMenu] = useState<OpenMenu>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [dropTarget, setDropTarget] = useState<DropTarget>(null);
  const [dragging, setDragging] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  // Close the open menu on a click elsewhere or on Escape.
  useEffect(() => {
    if (!menu) return;
    const onDown = (e: MouseEvent) => {
      if (!menuRef.current?.contains(e.target as Node)) setMenu(null);
    };
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") setMenu(null);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [menu]);

  const folderIds = new Set(folders.map((f) => f.id));
  // A chat whose folder no longer exists belongs to the main list.
  const folderOf = (t: Thread) => (t.folderId && folderIds.has(t.folderId) ? t.folderId : null);
  const unfiled = threads.filter((t) => folderOf(t) === null);

  function newFolder(moveThreadId?: string) {
    const id = onCreateFolder("New folder");
    if (moveThreadId) onMoveThread(moveThreadId, id);
    setCollapsed((c) => {
      const next = new Set(c);
      next.delete(id);
      return next;
    });
    setEditingId(id);
    setMenu(null);
  }

  function toggle(id: string) {
    setCollapsed((c) => {
      const next = new Set(c);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function confirmDeleteThread(t: Thread) {
    setMenu(null);
    if (window.confirm(`Delete "${t.title}"?\n\nIt will be removed from your chat list.`)) onDeleteThread(t.id);
  }

  function confirmDeleteFolder(f: Folder) {
    setMenu(null);
    const n = threads.filter((t) => folderOf(t) === f.id).length;
    const note = n ? `\n\nIts ${n} chat${n === 1 ? "" : "s"} will move back to the main list.` : "";
    if (window.confirm(`Delete folder "${f.name}"?${note}`)) onDeleteFolder(f.id);
  }

  // ── Drag and drop ─────────────────────────────────────────────────────
  const dropProps = (target: Exclude<DropTarget, null>) => ({
    onDragOver: (e: DragEvent) => {
      if (!e.dataTransfer.types.includes(DRAG_TYPE)) return;
      e.preventDefault();
      e.stopPropagation();
      e.dataTransfer.dropEffect = "move";
      if (dropTarget !== target) setDropTarget(target);
    },
    onDragLeave: (e: DragEvent) => {
      if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
        setDropTarget((cur) => (cur === target ? null : cur));
      }
    },
    onDrop: (e: DragEvent) => {
      const id = e.dataTransfer.getData(DRAG_TYPE);
      e.preventDefault();
      e.stopPropagation();
      setDropTarget(null);
      setDragging(false);
      if (id) onMoveThread(id, target === "main" ? null : target);
    },
  });

  // ── Rows ──────────────────────────────────────────────────────────────
  function threadRow(t: Thread) {
    const current = folderOf(t);
    const open = menu?.kind === "thread" && menu.id === t.id;
    return (
      <li
        key={t.id}
        className={`${t.id === activeId ? "active" : ""} ${open ? "menu-open" : ""}`}
        draggable
        onDragStart={(e) => {
          e.dataTransfer.setData(DRAG_TYPE, t.id);
          e.dataTransfer.effectAllowed = "move";
          setMenu(null);
          setDragging(true);
        }}
        onDragEnd={() => {
          setDragging(false);
          setDropTarget(null);
        }}
      >
        <button className="thread" onClick={() => onSelect(t.id)} title={t.title}>
          {t.title}
        </button>
        <button
          className="row-menu-btn"
          aria-label={`Options for ${t.title}`}
          aria-haspopup="menu"
          aria-expanded={open}
          onClick={() => setMenu(open ? null : { kind: "thread", id: t.id })}
        >
          <MoreIcon />
        </button>
        {open && (
          <div className="row-menu" role="menu" ref={menuRef}>
            <div className="row-menu-label">Move to</div>
            {current !== null && (
              <button role="menuitem" onClick={() => (onMoveThread(t.id, null), setMenu(null))}>
                <InboxIcon /> Main list
              </button>
            )}
            {folders
              .filter((f) => f.id !== current)
              .map((f) => (
                <button key={f.id} role="menuitem" onClick={() => (onMoveThread(t.id, f.id), setMenu(null))}>
                  <FolderIcon /> <span className="ellipsis">{f.name}</span>
                </button>
              ))}
            <button role="menuitem" onClick={() => newFolder(t.id)}>
              <FolderPlusIcon /> New folder
            </button>
            <hr />
            <button role="menuitem" className="danger" onClick={() => confirmDeleteThread(t)}>
              <TrashIcon /> Delete chat
            </button>
          </div>
        )}
      </li>
    );
  }

  function folderSection(f: Folder) {
    const items = threads.filter((t) => folderOf(t) === f.id);
    const isCollapsed = collapsed.has(f.id);
    const open = menu?.kind === "folder" && menu.id === f.id;
    return (
      <section
        key={f.id}
        className={`folder ${dropTarget === f.id ? "drop-over" : ""}`}
        {...dropProps(f.id)}
      >
        <div className={`folder-row ${open ? "menu-open" : ""}`}>
          {editingId === f.id ? (
            <FolderNameInput
              initial={f.name}
              onDone={(name) => {
                if (name !== null) onRenameFolder(f.id, name);
                setEditingId(null);
              }}
            />
          ) : (
            <button
              className="folder-toggle"
              onClick={() => toggle(f.id)}
              onDoubleClick={() => setEditingId(f.id)}
              aria-expanded={!isCollapsed}
              title={f.name}
            >
              <ChevronIcon className={`chevron ${isCollapsed ? "" : "open"}`} />
              <FolderIcon />
              <span className="ellipsis">{f.name}</span>
              <span className="count">{items.length}</span>
            </button>
          )}
          <button
            className="row-menu-btn"
            aria-label={`Options for folder ${f.name}`}
            aria-haspopup="menu"
            aria-expanded={open}
            onClick={() => setMenu(open ? null : { kind: "folder", id: f.id })}
          >
            <MoreIcon />
          </button>
          {open && (
            <div className="row-menu" role="menu" ref={menuRef}>
              <button role="menuitem" onClick={() => (setEditingId(f.id), setMenu(null))}>
                <PencilIcon /> Rename
              </button>
              <button role="menuitem" className="danger" onClick={() => confirmDeleteFolder(f)}>
                <TrashIcon /> Delete folder
              </button>
            </div>
          )}
        </div>
        {!isCollapsed &&
          (items.length ? (
            <ul className="folder-items">{items.map(threadRow)}</ul>
          ) : (
            <p className="muted folder-empty">Empty — drag chats here or use ⋯ › Move to.</p>
          ))}
      </section>
    );
  }

  return (
    <aside className="sidebar">
      <div className="sidebar-top">
        <div className="brand">
          <BotMark size={34} />
          <span>Otto</span>
        </div>
        <div className="new-row">
          <button className="btn-new" onClick={onNewChat}>
            <PlusIcon /> New chat
          </button>
          <button className="btn-round sm" onClick={() => newFolder()} aria-label="New folder" title="New folder">
            <FolderPlusIcon />
          </button>
        </div>
      </div>

      <nav className="thread-list" aria-label="Chats and folders">
        {folders.length > 0 && (
          <>
            <h2 className="group-label">Folders</h2>
            {folders.map(folderSection)}
          </>
        )}

        <div className={`main-list ${dropTarget === "main" ? "drop-over" : ""}`} {...dropProps("main")}>
          {threads.length === 0 && <p className="muted empty">No chats yet.</p>}
          {threads.length > 0 && unfiled.length === 0 && (
            <p className="muted empty">{dragging ? "Drop here to take it out of its folder." : "Every chat is in a folder."}</p>
          )}
          {byDate(unfiled).map((g) => (
            <section key={g.label}>
              <h2 className="group-label">{g.label}</h2>
              <ul>{g.items.map(threadRow)}</ul>
            </section>
          ))}
        </div>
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

/** Inline folder-name editor. Enter or blur saves; Escape cancels (null). */
function FolderNameInput({ initial, onDone }: { initial: string; onDone: (name: string | null) => void }) {
  const [value, setValue] = useState(initial);
  const ref = useRef<HTMLInputElement>(null);
  const done = useRef(false);

  useEffect(() => {
    ref.current?.focus();
    ref.current?.select();
  }, []);

  const finish = (name: string | null) => {
    if (done.current) return;
    done.current = true;
    onDone(name);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter") finish(value);
    else if (e.key === "Escape") finish(null);
  };

  return (
    <input
      ref={ref}
      className="folder-name-input"
      value={value}
      maxLength={60}
      aria-label="Folder name"
      onChange={(e) => setValue(e.target.value)}
      onKeyDown={onKeyDown}
      onBlur={() => finish(value)}
    />
  );
}
