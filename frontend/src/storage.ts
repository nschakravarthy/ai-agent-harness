// localStorage helpers. Every access is wrapped: storage can be unavailable
// (private mode, blocked site data) and the app must still run without it.

import type { AuthSession, Folder, Thread } from "./types";

const SESSION_KEY = "otto.session";
const threadsKey = (userId: string) => `otto.threads.${userId}`;
const foldersKey = (userId: string) => `otto.folders.${userId}`;
const hiddenKey = (userId: string) => `otto.hidden.${userId}`;

function read<T>(key: string): T | null {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}

function write(key: string, value: unknown): void {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* quota or disabled storage — nothing to do */
  }
}

function remove(key: string): void {
  try {
    localStorage.removeItem(key);
  } catch {
    /* ignore */
  }
}

export const sessionStore = {
  load: () => read<AuthSession>(SESSION_KEY),
  save: (s: AuthSession) => write(SESSION_KEY, s),
  clear: () => remove(SESSION_KEY),
};

/** Threads are namespaced per user so two accounts on one browser don't mix. */
export const threadStore = {
  load: (userId: string) => read<Thread[]>(threadsKey(userId)) ?? [],
  save: (userId: string, threads: Thread[]) => write(threadsKey(userId), threads),
};

export const folderStore = {
  load: (userId: string) => read<Folder[]>(foldersKey(userId)) ?? [],
  save: (userId: string, folders: Folder[]) => write(foldersKey(userId), folders),
};

/**
 * Session ids the user deleted from their list. Deleting is client-side only:
 * the backend keeps the conversation and keeps listing it, so this is what
 * stops the next server list from bringing it back.
 */
export const hiddenStore = {
  load: (userId: string) => read<string[]>(hiddenKey(userId)) ?? [],
  save: (userId: string, ids: string[]) => write(hiddenKey(userId), ids),
};
