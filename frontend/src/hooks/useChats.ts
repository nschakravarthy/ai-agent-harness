import { useCallback, useEffect, useRef, useState } from "react";
import { createSession, fetchMessages, fetchSessions, sendMessage } from "../api/chat";
import { threadStore } from "../storage";
import type { ChatMessage, SessionSummary, Thread } from "../types";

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
 */
function mergeSessions(local: Thread[], sessions: SessionSummary[]): Thread[] {
  const bySession = new Map(local.filter((t) => t.sessionId).map((t) => [t.sessionId, t]));
  const listed = new Set(sessions.map((s) => s.session_id));
  const fromServer = sessions.map((s): Thread => {
    const cached = bySession.get(s.session_id);
    return {
      id: cached?.id ?? s.session_id,
      sessionId: s.session_id,
      title: s.title,
      messages: cached?.messages ?? [],
      createdAt: Date.parse(s.created_at),
      updatedAt: Math.max(Date.parse(s.updated_at), cached?.updatedAt ?? 0),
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
        if (!cancelled) setThreads((ts) => mergeSessions(ts, sessions));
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
          patch(thread.id, (t) => ({ ...t, sessionId: sid }));
        }
        const res = await sendMessage(sessionId, userMsg.content);
        const reply: ChatMessage = {
          id: uid(),
          role: "assistant",
          content: res.reply ?? NO_REPLY,
          createdAt: Date.now(),
        };
        patch(thread.id, (t) => ({
          ...t,
          messages: [...t.messages, reply],
          updatedAt: Date.now(),
        }));
      } catch (err) {
        const message = err instanceof Error ? err.message : String(err);
        patch(thread.id, (t) => ({
          ...t,
          messages: t.messages.map((m) => (m.id === userMsg.id ? { ...m, error: message } : m)),
        }));
      } finally {
        setPending((p) => {
          const next = new Set(p);
          next.delete(thread.id);
          return next;
        });
      }
    },
    [patch],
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
      const cleared = { ...msg, error: undefined };
      patch(thread.id, (t) => ({
        ...t,
        messages: t.messages.map((m) => (m.id === messageId ? cleared : m)),
      }));
      void runTurn(thread, cleared);
    },
    [threads, activeId, patch, runTurn],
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
  };
}
