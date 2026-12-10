import type { ChatMessage, ChatResponse, MessageOut, SessionResponse, SessionSummary } from "../types";
import { ApiError, fetchOk, request } from "./client";

/** Creates a backend Session row; its id is the conversation's `x-session-id`. */
export const createSession = () =>
  request<SessionResponse>("/conversation/session", { method: "POST" });

export const sendMessage = (sessionId: string, message: string) =>
  request<ChatResponse>("/conversation/chat", {
    method: "POST",
    body: { message },
    headers: { "x-session-id": sessionId },
  });

/** One frame from `POST /conversation/chat/stream` (see api/conversation/sse.py). */
export type StreamEvent =
  | { type: "text"; text: string }
  | { type: "tool_start"; name: string }
  | { type: "tool_end"; name: string; is_error: boolean }
  | { type: "truncated" }
  | { type: "done"; reply: string | null }
  | { type: "error"; kind: string; detail: string };

/**
 * A run that failed after the 200 went out. `kind` is the harness error's
 * class name ("ProviderOverloaded", "ContextTooLong", …, or "Unknown") for
 * the UI to branch on; `message` is the server's text for the person.
 */
export class StreamError extends ApiError {
  constructor(
    public kind: string,
    message: string,
  ) {
    super(0, message);
    this.name = "StreamError";
  }
}

export interface StreamResult {
  reply: string | null;
  /**
   * False when the stream ended without a "done" frame. The server sends
   * "done" only after the turn is committed, so without it the reply may
   * not survive a reload.
   */
  saved: boolean;
}

/**
 * Runs one turn over SSE. EventSource can't be used: it is GET-only, and
 * this is a POST with a body and auth headers. So: fetch, and read the body.
 *
 * HTTP errors (400/404/401) arrive before the stream starts and throw an
 * ApiError as usual. An "error" frame — the run failed after the 200 went
 * out — throws a StreamError, and nothing was stored. A "truncated" frame is
 * not a failure: the reply hit the length limit, is still stored, and "done"
 * follows as usual.
 */
export async function streamMessage(
  sessionId: string,
  message: string,
  onEvent: (event: StreamEvent) => void,
): Promise<StreamResult> {
  const res = await fetchOk("/conversation/chat/stream", {
    method: "POST",
    body: { message },
    headers: { "x-session-id": sessionId },
  });
  if (!res.body) throw new ApiError(0, "The response could not be streamed.");

  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  let result: StreamResult = { reply: null, saved: false };

  const handle = (part: string) => {
    if (!part.startsWith("data: ")) return;
    const event = JSON.parse(part.slice(6)) as StreamEvent;
    if (event.type === "error") throw new StreamError(event.kind ?? "Unknown", event.detail);
    if (event.type === "done") result = { reply: event.reply, saved: true };
    onEvent(event);
  };

  try {
    for (;;) {
      let chunk: ReadableStreamReadResult<string>;
      try {
        chunk = await reader.read();
      } catch {
        // Connection dropped mid-stream; whatever arrived is all there is.
        break;
      }
      if (chunk.done) break;
      buffer += chunk.value;
      // Frames end with a blank line, and a chunk can split one in half,
      // so the trailing partial stays in the buffer for the next read.
      const parts = buffer.split("\n\n");
      buffer = parts.pop() ?? "";
      parts.forEach(handle);
    }
    if (buffer.trim()) handle(buffer.trim());
  } finally {
    reader.cancel().catch(() => {});
  }
  return result;
}

/** The user's conversations, newest first. Sessions with no messages are left out. */
export const fetchSessions = () => request<SessionSummary[]>("/conversation/sessions");

/** One conversation's history, as the chat window shows it. */
export const fetchMessages = async (sessionId: string): Promise<ChatMessage[]> =>
  toChatMessages(await request<MessageOut[]>(`/conversation/sessions/${sessionId}/messages`));

/**
 * Stored rows to what the live chat shows: each question and each turn's
 * final answer.
 *
 * The rows also hold the tool traffic in between, which the chat never
 * displays. Branching on `kind` rather than `role` matters here: tool results
 * are stored with role "user". An assistant row followed by a tool result is
 * one that called a tool; its text is a preamble, not the answer, and its
 * `content` carries a "[called …]" rendering too, so it is skipped.
 */
export function toChatMessages(rows: MessageOut[]): ChatMessage[] {
  const out: ChatMessage[] = [];
  rows.forEach((row, i) => {
    if (row.kind !== "text") return;
    const base = { id: row.message_id, content: row.content, createdAt: Date.parse(row.created_at) };
    if (row.role === "user") {
      out.push({ ...base, role: "user" });
    } else if (row.role === "agent" || row.role === "assistant") {
      if (rows[i + 1]?.kind !== "tool_result") out.push({ ...base, role: "assistant" });
    }
  });
  return out;
}
