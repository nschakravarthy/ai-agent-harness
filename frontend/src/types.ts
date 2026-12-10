// Shapes mirrored from the backend. Keep in sync with:
//   api/user/schemas.py          (UserCreate, UserResponse, RefreshTokenResponse)
//   api/conversation/schemas.py  (SessionResponse, ChatRequest, ChatResponse,
//                                 MessageOut, SessionSummary)

export interface UserCreate {
  email: string;
  password: string;
}

export interface UserResponse {
  user_id: string;
  access_token: string;
  refresh_token: string;
  session_id: string;
  token_type: string;
  expires_in: number; // seconds
}

export interface RefreshTokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
}

export interface SessionResponse {
  session_id: string;
}

export interface ChatRequest {
  message: string;
}

/**
 * One stored message. Branch on `kind`, not `role`: a tool result is stored
 * with role "user", and must not be shown as something the person typed.
 */
export interface MessageOut {
  message_id: string;
  role: "user" | "agent" | "assistant" | "system";
  kind: "text" | "tool_call" | "tool_result";
  content: string;
  position: number;
  created_at: string; // ISO 8601
}

export interface ChatResponse {
  session_id: string;
  reply: string | null;
  /** Every row the turn stored, oldest first. */
  messages: MessageOut[];
}

/** One conversation in `GET /conversation/sessions`, newest first. */
export interface SessionSummary {
  session_id: string;
  title: string;
  created_at: string; // ISO 8601
  updated_at: string; // ISO 8601, the newest message's time
}

// ── Client-side only ────────────────────────────────────────────────────

/** What the app keeps about the logged-in user. */
export interface AuthSession {
  userId: string;
  email: string;
  accessToken: string;
  refreshToken: string;
}

export type Role = "user" | "assistant";

export interface ChatMessage {
  id: string;
  role: Role;
  content: string;
  createdAt: number;
  /** Set when the turn failed; the message can be retried. */
  error?: string;
  /** The server's failure kind, when the turn failed mid-stream (see StreamError). */
  errorKind?: string;
  /** An assistant reply still arriving over the stream. */
  streaming?: boolean;
  /** The tool running right now, while streaming. */
  activity?: string;
  /** The stream ended without confirming the reply was stored. */
  warning?: string;
  /** The reply hit the length limit and stops mid-thought. */
  truncated?: boolean;
}

/**
 * One conversation in the sidebar. `sessionId` is the backend Session row
 * (sent as `x-session-id`); it is null until the first message is sent, so
 * clicking "New chat" doesn't create empty sessions server-side.
 */
export interface Thread {
  id: string;
  sessionId: string | null;
  title: string;
  messages: ChatMessage[];
  createdAt: number;
  updatedAt: number;
  /** The sidebar folder it is filed in; absent or null = the main list. Client-side only. */
  folderId?: string | null;
}

/** A sidebar folder. Kept in localStorage only; the backend knows nothing of folders. */
export interface Folder {
  id: string;
  name: string;
  createdAt: number;
}
