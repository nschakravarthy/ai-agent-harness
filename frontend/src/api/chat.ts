import type { ChatMessage, ChatResponse, MessageOut, SessionResponse, SessionSummary } from "../types";
import { request } from "./client";

/** Creates a backend Session row; its id is the conversation's `x-session-id`. */
export const createSession = () =>
  request<SessionResponse>("/conversation/session", { method: "POST" });

export const sendMessage = (sessionId: string, message: string) =>
  request<ChatResponse>("/conversation/chat", {
    method: "POST",
    body: { message },
    headers: { "x-session-id": sessionId },
  });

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
