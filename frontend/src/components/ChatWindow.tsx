import { useEffect, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import type { Thread } from "../types";

interface Props {
  thread: Thread | null;
  pending: boolean;
  notice: string | null;
  onSend: (text: string) => void;
  onRetry: (messageId: string) => void;
  onOpenSidebar: () => void;
}

export default function ChatWindow({ thread, pending, notice, onSend, onRetry, onOpenSidebar }: Props) {
  const [draft, setDraft] = useState("");
  const endRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const messages = thread?.messages ?? [];

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages.length, pending]);

  useEffect(() => {
    inputRef.current?.focus();
  }, [thread?.id]);

  // Grow the textarea with its content, up to the CSS max-height.
  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [draft]);

  function submit(e?: FormEvent) {
    e?.preventDefault();
    if (!draft.trim() || pending) return;
    onSend(draft);
    setDraft("");
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  }

  return (
    <main className="chat">
      <header className="chat-header">
        <button className="btn-icon menu" onClick={onOpenSidebar} aria-label="Open chats">
          ☰
        </button>
        <h1>{thread?.title ?? "New chat"}</h1>
      </header>

      {notice && <div className="notice">Couldn't load chats from the server: {notice}</div>}

      <div className="messages" aria-live="polite">
        {messages.length === 0 ? (
          <div className="welcome">
            <h2>How can I help?</h2>
            <p className="muted">Ask Otto anything to start a new conversation.</p>
          </div>
        ) : (
          messages.map((m) => (
            <div key={m.id} className={`msg ${m.role}`}>
              <div className="bubble">{m.content}</div>
              {m.error && (
                <div className="msg-error">
                  {m.error}{" "}
                  <button className="link" onClick={() => onRetry(m.id)} disabled={pending}>
                    Retry
                  </button>
                </div>
              )}
            </div>
          ))
        )}
        {pending && (
          <div className="msg assistant">
            <div className="bubble typing" aria-label="Otto is thinking">
              <span />
              <span />
              <span />
            </div>
          </div>
        )}
        <div ref={endRef} />
      </div>

      <form className="composer" onSubmit={submit}>
        <textarea
          ref={inputRef}
          rows={1}
          placeholder="Message Otto…"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={onKeyDown}
          aria-label="Message"
        />
        <button type="submit" className="btn-send" disabled={!draft.trim() || pending} aria-label="Send">
          ↑
        </button>
      </form>
      <p className="hint muted">Enter to send · Shift+Enter for a new line</p>
    </main>
  );
}
