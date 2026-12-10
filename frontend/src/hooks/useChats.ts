import { useCallback, useEffect, useRef, useState } from "react";
import { createSession, fetchMessages, fetchSessions, StreamError, streamMessage } from "../api/chat";
import { folderStore, hiddenStore, threadStore } from "../storage";
import type { ChatMessage, Folder, SessionSummary, Thread } from "../types";

const uid = () =>
  typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`;

const titleFrom = (text: string) => {
  const line = text.trim().split("\n")[0];
  return line.length > 48 ? `${line.slice(0, 48)}…` : line || "New chat";
};

const NO_REPLY = "(The server accepted the message but returned no reply.)";

/**
 * The server's list, merged into the local cache.
 *
 * The server is the record: every conversation it lists appears, with its
 * title and times, keeping the cached messages (and the local id, so an open
 * chat stays open) until its history is fetched. A local thread the server
 * does not list survives only if the server could not have it yet — never
 * sent, still sending, or a first turn that failed, which stores nothing. One
 * that already has a reply but is not listed is stale, and is dropped.
 *
 * Sessions the user deleted (`hidden`) are skipped: the server still has them.
 * The folder a chat is filed in exists only here, so it is carried over.
 */
function mergeSessions(local: Thread[], sessions: SessionSummary[], hidden: Set<string>): Thread[] {
  const bySession = new Map(local.filter((t) => t.sessionId).map((t) => [t.sessionId, t]));
  const listed = new Set(sessions.map((s) => s.session_id));
  const visible = sessions.filter((s) => !hidden.has(s.session_id));
  const fromServer = visible.map((s): Thread => {
    const cached = bySession.get(s.session_id);
    return {
      id: cached?.id ?? s.session_id,
      sessionId: s.session_id,
      title: s.title,
      messages: cached?.messages ?? [],
      createdAt: Date.parse(s.created_at),
      updatedAt: Math.max(Date.parse(s.updated_at), cached?.updatedAt ?? 0),
      folderId: cached?.folderId ?? null,
    };
  });
  const localOnly = local.filter(
    (t) =>
      !(t.sessionId && listed.has(t.sessionId)) &&
      !t.messages.some((m) => m.role === "assistant"),
  );
  return [...fromServer, ...localOnly];
}

/**
 * A fetched history, plus any failed messages from the cache that came after
 * it. A failed turn stores nothing, so the server never has them, and
 * dropping them would lose the Retry the user may still want.
 */
function withLocalFailures(server: ChatMessage[], cached: ChatMessage[]): ChatMessage[] {
  const lastStored = server.length ? server[server.length - 1].createdAt : 0;
  return [...server, ...cached.filter((m) => m.error && m.createdAt > lastStored)];
}

export function useChats(userId: string) {
  const [threads, setThreads] = useState<Thread[]>(() => threadStore.load(userId));
  // null = a fresh, unsaved chat. It becomes a Thread on the first send.
  const [activeId, setActiveId] = useState<string | null>(null);
  const [pending, setPending] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState<Set<string>>(new Set());
  const [loadError, setLoadError] = useState<string | null>(null);
  // Sessions whose history has been fetched since this page opened. A ref, not
  // state: nothing renders from it, and it must not trigger a refetch.
  const fetched = useRef<Set<string>>(new Set());
  const [folders, setFolders] = useState<Folder[]>(() => folderStore.load(userId));
  // Deleted sessions. A ref: nothing renders from it, it only filters merges.
  const hidden = useRef<Set<string>>(new Set(hiddenStore.load(userId)));
  // Threads deleted before their session existed (first turn still in flight):
  // their session id is hidden as soon as it is known.
  const deletedLocal = useRef<Set<string>>(new Set());

  const hide = useCallback(
    (sessionId: string) => {
      hidden.current.add(sessionId);
      hiddenStore.save(userId, [...hidden.current]);
    },
    [userId],
  );

  useEffect(() => {
    folderStore.save(userId, folders);
  }, [userId, folders]);

  // Persist every change. The page is keyed by userId (see App.tsx), so this
  // hook never sees one user's threads under another user's id.
  useEffect(() => {
    threadStore.save(userId, threads);
  }, [userId, threads]);

  // Initial load: the cache renders at once, then the server's list is merged
  // in. Merged inside the updater, so a message sent while the list is in
  // flight is not overwritten by it.
  useEffect(() => {
    let cancelled = false;
    fetchSessions()
      .then((sessions) => {
        if (!cancelled) setThreads((ts) => mergeSessions(ts, sessions, hidden.current));
      })
      .catch((err: Error) => {
        if (!cancelled) setLoadError(err.message);
      });
    return () => {
      cancelled = true;
    };
  }, [userId]);

  /** Opens a thread, fetching its history the first time it is opened. */
  const select = useCallback(
    (id: string) => {
      setActiveId(id);
      const thread = threads.find((t) => t.id === id);
      const sessionId = thread?.sessionId;
      if (!thread || !sessionId || fetched.current.has(sessionId)) return;
      fetched.current.add(sessionId);
      const before = new Set(thread.messages.map((m) => m.id));

      setLoading((l) => new Set(l).add(id));
      fetchMessages(sessionId)
        .then((messages) =>
          setThreads((ts) =>
            ts.map((t) => {
              if (t.id !== id) return t;
              // Sent to while the fetch was in flight: the history may or may
              // not include that turn, so leave the thread alone rather than
              // drop or duplicate it, and fetch again next time.
              if (t.messages.some((m) => !before.has(m.id))) {
                fetched.current.delete(sessionId);
                return t;
              }
              return { ...t, messages: withLocalFailures(messages, t.messages) };
            }),
          ),
        )
        .catch((err: Error) => {
          // Keep the cached messages, and try again next time it is opened.
          fetched.current.delete(sessionId);
          setLoadError(err.message);
        })
        .finally(() =>
          setLoading((l) => {
            const next = new Set(l);
            next.delete(id);
            return next;
          }),
        );
    },
    [threads],
  );

  const patch = useCallback((id: string, fn: (t: Thread) => Thread) => {
    setThreads((ts) => ts.map((t) => (t.id === id ? fn(t) : t)));
  }, []);

  /** Runs one turn for a user message that is already in the thread. */
  const runTurn = useCallback(
    async (thread: Thread, userMsg: ChatMessage) => {
      setPending((p) => new Set(p).add(thread.id));
      try {
        let sessionId = thread.sessionId;
        if (!sessionId) {
          sessionId = (await createSession()).session_id;
          const sid = sessionId;
          if (deletedLocal.current.has(thread.id)) hide(sid);
          patch(thread.id, (t) => ({ ...t, sessionId: sid }));
        }
        const replyId = uid();
        const editReply = (fn: (m: ChatMessage) => ChatMessage) =>
          patch(thread.id, (t) => ({
            ...t,
            messages: t.messages.map((m) => (m.id === replyId ? fn(m) : m)),
          }));
        patch(thread.id, (t) => ({
          ...t,
          messages: [
            ...t.messages,
            { id: replyId, role: "assistant", content: "", createdAt: Date.now(), streaming: true },
          ],
        }));

        let afterTool = false;
        try {
          const { reply, saved } = await streamMessage(sessionId, userMsg.content, (ev) => {
            if (ev.type === "text") {
              // Text after a tool call starts a new paragraph, not mid-sentence.
              const sep = afterTool ? "\n\n" : "";
              afterTool = false;
              editReply((m) => ({ ...m, content: m.content ? m.content + sep + ev.text : ev.text }));
            } else if (ev.type === "tool_start") {
              editReply((m) => ({ ...m, activity: ev.name }));
            } else if (ev.type === "tool_end") {
              afterTool = true;
              editReply((m) => ({ ...m, activity: undefined }));
            } else if (ev.type === "truncated") {
              editReply((m) => ({ ...m, truncated: true }));
            }
          });
          editReply((m) => ({
            ...m,
            // Once stored, show the final answer as a reload would (the stream
            // also carried the preambles before tool calls). Unconfirmed,
            // keep what was read and say it may be gone on reload.
            content: saved ? (reply ?? NO_REPLY) : m.content || NO_REPLY,
            streaming: false,
            activity: undefined,
            warning: saved ? undefined : "This reply may not have been saved.",
          }));
          patch(thread.id, (t) => ({ ...t, updatedAt: Date.now() }));
        } catch (err) {
          // Nothing was stored: drop the partial reply; the user message
          // gets the error and a Retry below.
          patch(thread.id, (t) => ({ ...t, messages: t.messages.filter((m) => m.id !== replyId) }));
          throw err;
        }
      } catch (err) {
        const message = err instanceof Error ? err.message : String(err);
        const errorKind = err instanceof StreamError ? err.kind : undefined;
        patch(thread.id, (t) => ({
          ...t,
          messages: t.messages.map((m) => (m.id === userMsg.id ? { ...m, error: message, errorKind } : m)),
        }));
      } finally {
        setPending((p) => {
          const next = new Set(p);
          next.delete(thread.id);
          return next;
        });
      }
    },
    [patch, hide],
  );

  const send = useCallback(
    (text: string) => {
      const content = text.trim();
      if (!content) return;
      const now = Date.now();
      const userMsg: ChatMessage = { id: uid(), role: "user", content, createdAt: now };

      let thread = threads.find((t) => t.id === activeId);
      if (!thread) {
        thread = {
          id: uid(),
          sessionId: null,
          title: titleFrom(content),
          messages: [userMsg],
          createdAt: now,
          updatedAt: now,
          folderId: null,
        };
        const created = thread;
        setThreads((ts) => [created, ...ts]);
        setActiveId(created.id);
      } else {
        thread = { ...thread, messages: [...thread.messages, userMsg], updatedAt: now };
        const updated = thread;
        patch(updated.id, () => updated);
      }
      void runTurn(thread, userMsg);
    },
    [threads, activeId, patch, runTurn],
  );

  /** Re-sends a failed user message. */
  const retry = useCallback(
    (messageId: string) => {
      const thread = threads.find((t) => t.id === activeId);
      const msg = thread?.messages.find((m) => m.id === messageId);
      if (!thread || !msg) return;
      const cleared = { ...msg, error: undefined, errorKind: undefined };
      patch(thread.id, (t) => ({
        ...t,
        messages: t.messages.map((m) => (m.id === messageId ? cleared : m)),
      }));
      void runTurn(thread, cleared);
    },
    [threads, activeId, patch, runTurn],
  );

  // ── Folders and deleting (all client-side) ──────────────────────────────

  /** Creates an empty folder and returns its id. */
  const createFolder = useCallback((name: string) => {
    const folder: Folder = { id: uid(), name: name.trim() || "New folder", createdAt: Date.now() };
    setFolders((fs) => [...fs, folder]);
    return folder.id;
  }, []);

  const renameFolder = useCallback((id: string, name: string) => {
    const trimmed = name.trim();
    if (!trimmed) return;
    setFolders((fs) => fs.map((f) => (f.id === id ? { ...f, name: trimmed } : f)));
  }, []);

  /** Removes the folder; its chats go back to the main list, none are deleted. */
  const deleteFolder = useCallback((id: string) => {
    setFolders((fs) => fs.filter((f) => f.id !== id));
    setThreads((ts) => ts.map((t) => (t.folderId === id ? { ...t, folderId: null } : t)));
  }, []);

  /** Files a chat in a folder, or back in the main list with `null`. */
  const moveThread = useCallback(
    (threadId: string, folderId: string | null) => patch(threadId, (t) => ({ ...t, folderId })),
    [patch],
  );

  /**
   * Removes a chat from this user's list. The backend keeps the conversation;
   * its session id is remembered so the server's list does not restore it.
   */
  const deleteThread = useCallback(
    (id: string) => {
      const thread = threads.find((t) => t.id === id);
      if (!thread) return;
      if (thread.sessionId) hide(thread.sessionId);
      else deletedLocal.current.add(id);
      setThreads((ts) => ts.filter((t) => t.id !== id));
      setActiveId((cur) => (cur === id ? null : cur));
    },
    [threads, hide],
  );

  const sorted = [...threads].sort((a, b) => b.updatedAt - a.updatedAt);
  const active = threads.find((t) => t.id === activeId) ?? null;

  return {
    threads: sorted,
    active,
    activeId,
    isPending: active ? pending.has(active.id) : false,
    isLoading: active ? loading.has(active.id) : false,
    loadError,
    select,
    newChat: () => setActiveId(null),
    send,
    retry,
    folders,
    createFolder,
    renameFolder,
    deleteFolder,
    moveThread,
    deleteThread,
  };
}
