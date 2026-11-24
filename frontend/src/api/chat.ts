import type { ChatResponse, SessionResponse, Thread } from "../types";
import { ApiError, request } from "./client";

/** Creates a backend Session row; its id is the conversation's `x-session-id`. */
export const createSession = () =>
  request<SessionResponse>("/conversation/session", { method: "POST" });

export const sendMessage = (sessionId: string, message: string) =>
  request<ChatResponse>("/conversation/chat", {
    method: "POST",
    body: { message },
    headers: { "x-session-id": sessionId },
  });

/**
 * The thread list. There is no "list my conversations" endpoint yet, so this
 * probes `GET /user/chats` and falls back to the local cache on 404. Once the
 * route exists, map its response to `Thread[]` here and the sidebar will use
 * it with no other changes.
 */
export async function fetchThreads(fallback: () => Thread[]): Promise<Thread[]> {
  try {
    return await request<Thread[]>("/user/chats");
  } catch (err) {
    if (err instanceof ApiError && (err.status === 404 || err.status === 405)) {
      return fallback();
    }
    throw err;
  }
}
