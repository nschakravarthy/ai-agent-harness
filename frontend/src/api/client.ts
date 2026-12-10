// Thin fetch wrapper: base URL, JSON, `Authorization: Token …`, error shaping,
// and a single transparent retry after refreshing an expired access token.

import type { RefreshTokenResponse } from "../types";

export const API_BASE: string = import.meta.env.VITE_API_BASE ?? "/api/v1";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/** Hooks the auth layer plugs in, so this module stays free of React. */
export interface TokenProvider {
  getAccessToken(): string | null;
  getRefreshToken(): string | null;
  onTokensRefreshed(tokens: RefreshTokenResponse): void;
  onAuthFailure(): void;
}

let tokens: TokenProvider | null = null;
export function setTokenProvider(p: TokenProvider | null) {
  tokens = p;
}

interface RequestOptions {
  method?: string;
  body?: unknown;
  headers?: Record<string, string>;
  auth?: boolean; // default true
}

/** FastAPI errors are `{detail: string}` or `{detail: [{msg, loc}, …]}`. */
async function errorMessage(res: Response): Promise<string> {
  try {
    const data = await res.json();
    const d = data?.detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d) && d.length) {
      return d.map((e: { msg?: string }) => e.msg ?? String(e)).join("; ");
    }
  } catch {
    /* not JSON */
  }
  return res.statusText || `Request failed (${res.status})`;
}

let refreshing: Promise<boolean> | null = null;

/** De-duplicated: concurrent 401s share one refresh call. */
function refreshTokens(): Promise<boolean> {
  if (refreshing) return refreshing;
  const refreshToken = tokens?.getRefreshToken();
  if (!refreshToken) return Promise.resolve(false);

  refreshing = (async () => {
    try {
      const res = await fetch(`${API_BASE}/user/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: refreshToken }),
      });
      if (!res.ok) return false;
      tokens?.onTokensRefreshed((await res.json()) as RefreshTokenResponse);
      return true;
    } catch {
      return false;
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

/**
 * Sends one authenticated request and returns the raw Response once it is
 * known to be OK: auth header, one refresh-and-retry on 401, and non-2xx
 * turned into an ApiError. The body is left unread, so a caller can stream it.
 */
export async function fetchOk(path: string, opts: RequestOptions = {}): Promise<Response> {
  const { method = "GET", body, headers = {}, auth = true } = opts;

  const send = () => {
    const h: Record<string, string> = { ...headers };
    if (body !== undefined) h["Content-Type"] = "application/json";
    const token = auth ? tokens?.getAccessToken() : null;
    // The backend's AuthMiddleware checks for "Token ", not "Bearer ".
    if (token) h["Authorization"] = `Token ${token}`;
    return fetch(`${API_BASE}${path}`, {
      method,
      headers: h,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  };

  let res: Response;
  try {
    res = await send();
  } catch {
    throw new ApiError(0, "Can't reach the server. Is the backend running?");
  }

  if (res.status === 401 && auth) {
    if (await refreshTokens()) {
      res = await send();
    }
    if (res.status === 401) {
      tokens?.onAuthFailure();
      throw new ApiError(401, await errorMessage(res));
    }
  }

  if (!res.ok) throw new ApiError(res.status, await errorMessage(res));
  return res;
}

export async function request<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const res = await fetchOk(path, opts);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}
