// Shapes mirrored from the backend. Keep in sync with:
//   api/user/schemas.py          (UserCreate, UserResponse, RefreshTokenResponse)
//   api/conversation/schemas.py  (SessionResponse, ChatRequest, ChatResponse)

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

export interface ChatResponse {
  session_id: string;
  reply: string | null;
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
}
