import { useCallback, useEffect, useState } from "react";
import { createSession, fetchThreads, sendMessage } from "../api/chat";
import { threadStore } from "../storage";
import type { ChatMessage, Thread } from "../types";

const uid = () =>
  typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`;

const titleFrom = (text: string) => {
  const line = text.trim().split("\n")[0];
  return line.length > 48 ? `${line.slice(0, 48)}…` : line || "New chat";
};

const NO_REPLY = "(The server accepted the message but returned no reply.)";

export function useChats(userId: string) {
  const [threads, setThreads] = useState<Thread[]>(() => threadStore.load(userId));
  // null = a fresh, unsaved chat. It becomes a Thread on the first send.
  const [activeId, setActiveId] = useState<string | null>(null);
  const [pending, setPending] = useState<Set<string>>(new Set());
  const [loadError, setLoadError] = useState<string | null>(null);

  // Persist every change. The page is keyed by userId (see App.tsx), so this
  // hook never sees one user's threads under another user's id.
  useEffect(() => {
    threadStore.save(userId, threads);
  }, [userId, threads]);

  // Initial load — server first, local cache as the fallback.
  useEffect(() => {
    let cancelled = false;
    fetchThreads(() => threadStore.load(userId))
      .then((list) => {
        if (!cancelled) setThreads(list);
      })
      .catch((err: Error) => {
        if (!cancelled) setLoadError(err.message);
      });
    return () => {
      cancelled = true;
    };
  }, [userId]);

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

  const deleteThread = useCallback((id: string) => {
    setThreads((ts) => ts.filter((t) => t.id !== id));
    setActiveId((cur) => (cur === id ? null : cur));
  }, []);

  const sorted = [...threads].sort((a, b) => b.updatedAt - a.updatedAt);
  const active = threads.find((t) => t.id === activeId) ?? null;

  return {
    threads: sorted,
    active,
    activeId,
    isPending: active ? pending.has(active.id) : false,
    loadError,
    select: setActiveId,
    newChat: () => setActiveId(null),
    send,
    retry,
    deleteThread,
  };
}
