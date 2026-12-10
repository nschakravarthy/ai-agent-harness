import { useEffect, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import Markdown from "react-markdown";
import type { Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Thread } from "../types";
import BotMark from "./BotMark";
import { CheckIcon, CopyIcon, MenuIcon, NewChatIcon, SendIcon, SparkleIcon } from "./Icons";

interface Props {
  thread: Thread | null;
  pending: boolean;
  /** The thread's history is being fetched. */
  loading: boolean;
  notice: string | null;
  email: string;
  onSend: (text: string) => void;
  onRetry: (messageId: string) => void;
  onNewChat: () => void;
  onOpenSidebar: () => void;
}

// Links leave the app in a new tab; images load lazily and can't overflow the bubble.
// react-markdown ignores raw HTML by default, so model output can't inject markup.
const markdownComponents: Components = {
  a: ({ node: _node, ...props }) => <a {...props} target="_blank" rel="noopener noreferrer" />,
  // Search results point at other people's sites, many of which refuse hotlinked
  // requests carrying a foreign Referer. Sending none gets past most of them; any
  // that still fail are hidden rather than left as a broken-image icon.
  img: ({ node: _node, alt, ...props }) => (
    <img
      {...props}
      alt={alt ?? ""}
      loading="lazy"
      referrerPolicy="no-referrer"
      onError={(e) => {
        e.currentTarget.style.display = "none";
      }}
    />
  ),
};

const timeOf =(ts: number) => new Date(ts).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

export default function ChatWindow({
  thread,
  pending,
  loading,
  notice,
  email,
  onSend,
  onRetry,
  onNewChat,
  onOpenSidebar,
}: Props) {
  const [draft, setDraft] = useState("");
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const messages = thread?.messages ?? [];
  const initial = email.trim().charAt(0).toUpperCase() || "?";
  const last = messages[messages.length - 1];
  // A streaming reply shows its own progress, so the separate "thinking"
  // bubble is only for the gap before it appears. `pending` also guards
  // against a `streaming` flag left in the cache by a tab closed mid-reply.
  const live = (m: (typeof messages)[number]) => pending && !!m.streaming;
  const lastIsLive = !!last && live(last);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages.length, pending, last?.content.length, last?.activity]);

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

  async function copy(id: string, text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(id);
      setTimeout(() => setCopiedId((cur) => (cur === id ? null : cur)), 1500);
    } catch {
      // Clipboard can be unavailable (non-secure origin); nothing useful to show.
    }
  }

  return (
    <main className="chat">
      <header className="chat-header">
        <button className="btn-round menu" onClick={onOpenSidebar} aria-label="Open chats">
          <MenuIcon />
        </button>
        <h1>{thread?.title ?? "Otto"}</h1>
        <button className="btn-round" onClick={onNewChat} aria-label="New chat" title="New chat">
          <NewChatIcon />
        </button>
      </header>

      {notice && <div className="notice">Couldn't load from the server: {notice}</div>}

      <div className="messages" aria-live="polite">
        {messages.length === 0 && loading ? (
          <p className="muted history-loading">Loading conversation…</p>
        ) : messages.length === 0 ? (
          <div className="welcome">
            <div className="bot-hero">
              <BotMark size={148} badge blink />
            </div>
            <span className="pill-badge">
              <SparkleIcon /> AI Agent
            </span>
            <h2>
              How can I <span className="grad-text">help you</span> today?
            </h2>
          </div>
        ) : (
          messages.map((m) => (
            <div key={m.id} className={`msg ${m.role}`}>
              <div className="avatar" aria-hidden>
                {m.role === "assistant" ? <BotMark size={22} /> : initial}
              </div>
              <div className="msg-body">
                {m.role === "assistant" && live(m) && !m.content ? (
                  <div className="bubble typing" aria-label="Otto is thinking">
                    <span />
                    <span />
                    <span />
                  </div>
                ) : m.role === "assistant" ? (
                  <div className="bubble markdown">
                    <Markdown remarkPlugins={[remarkGfm]} components={markdownComponents}>
                      {m.content}
                    </Markdown>
                  </div>
                ) : (
                  <div className="bubble">{m.content}</div>
                )}
                {live(m) && m.activity && (
                  <div className="tool-chip" role="status">
                    Running {m.activity}…
                  </div>
                )}
                <div className="meta">
                  {m.role === "assistant" && !live(m) && (
                    <button
                      className="meta-btn"
                      onClick={() => copy(m.id, m.content)}
                      aria-label={copiedId === m.id ? "Copied" : "Copy reply"}
                      title={copiedId === m.id ? "Copied" : "Copy"}
                    >
                      {copiedId === m.id ? <CheckIcon /> : <CopyIcon />}
                    </button>
                  )}
                  <time dateTime={new Date(m.createdAt).toISOString()}>{timeOf(m.createdAt)}</time>
                </div>
                {m.truncated && !live(m) && <div className="msg-warning">…reply was cut off</div>}
                {m.warning && <div className="msg-warning">{m.warning}</div>}
                {m.error && (
                  <div className="msg-error">
                    {m.error}{" "}
                    {m.errorKind === "ContextTooLong" ? (
                      // Retrying sends the same oversized transcript and fails
                      // the same way; a new chat, with the message carried
                      // over, is the only way forward.
                      <button
                        className="link"
                        onClick={() => {
                          onNewChat();
                          setDraft(m.content);
                        }}
                        disabled={pending}
                      >
                        Start a new chat
                      </button>
                    ) : (
                      <button className="link" onClick={() => onRetry(m.id)} disabled={pending}>
                        Retry
                      </button>
                    )}
                  </div>
                )}
              </div>
            </div>
          ))
        )}
        {pending && !lastIsLive && (
          <div className="msg assistant">
            <div className="avatar" aria-hidden>
              <BotMark size={22} />
            </div>
            <div className="msg-body">
              <div className="bubble typing" aria-label="Otto is thinking">
                <span />
                <span />
                <span />
              </div>
            </div>
          </div>
        )}
        <div ref={endRef} />
      </div>

      <form className="composer" onSubmit={submit}>
        <div className="composer-strip">
          <span>Enter to send · Shift+Enter for a new line</span>
        </div>
        <div className="composer-box">
          <SparkleIcon className="composer-spark" />
          <textarea
            ref={inputRef}
            rows={1}
            placeholder="Ask anything…"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={onKeyDown}
            aria-label="Message"
          />
          <button type="submit" className="btn-send" disabled={!draft.trim() || pending} aria-label="Send">
            <SendIcon />
          </button>
        </div>
      </form>
    </main>
  );
}
