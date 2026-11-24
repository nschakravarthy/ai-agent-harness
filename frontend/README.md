# Otto — Frontend

A small React + Vite + TypeScript app for chatting with the Otto backend. It
gates on auth (login / register), then opens a chat UI with a sidebar to start
a new chat and browse previous chats.

## Stack

- **React 18** + **TypeScript**
- **Vite** dev server / bundler
- Plain CSS (no UI framework) — dark + light themes via `prefers-color-scheme`
- No router or state library; the app has two screens and uses React context

## Run it

```bash
cd frontend
cp .env.example .env        # optional — defaults work with the dev proxy
npm install
npm run dev                 # http://localhost:5173
```

The dev server proxies `/api/*` to the backend at `http://localhost:8000`
(see `vite.config.ts`), so start the backend first:

```bash
# from the repo root
docker compose up --build
```

`docker compose` also runs this app as the `frontend` service, with
`VITE_API_TARGET=http://backend:8000` so the proxy reaches the backend
container.

Other scripts: `npm run build` (typecheck + production bundle in `dist/`),
`npm run typecheck`, `npm run preview`.

## How it maps to the backend

| UI action                    | Backend call                                                    |
| ---------------------------- | --------------------------------------------------------------- |
| Register                     | `POST /api/v1/user/register` `{ email, password }`              |
| Log in                       | `POST /api/v1/user/login` `{ email, password }`                 |
| First message in a new chat  | `POST /api/v1/conversation/session` → `{ session_id }`          |
| Send a message               | `POST /api/v1/conversation/chat` `{ message }` + `x-session-id` |
| Access token expired (401)   | `POST /api/v1/user/refresh` `{ refresh_token }`, then retry once |

Auth uses the header format the backend's `AuthMiddleware` expects:
`Authorization: Token <access_token>` (not `Bearer`).

Each chat in the sidebar is one backend `Session`. "New chat" doesn't touch
the server; the session is created lazily when the first message is sent, so
abandoned empty chats don't leave rows behind. A failed turn (network error,
503 when the agent loop hits its iteration limit) marks the message with a
**Retry** link — the backend persists a turn atomically, so retrying is safe.

### Endpoints that don't exist yet

One thing is still missing on the backend; the frontend is written to light up
automatically once it's implemented:

- **Chat history / thread list.** There is no "list my conversations" endpoint.
  Threads are cached in `localStorage` (namespaced per user) so "previous chats"
  works today. `fetchThreads()` in `src/api/chat.ts` already probes
  `GET /user/chats` and falls back to the local cache on 404 — implement that
  route and swap the cache read for it.

## Project layout

```
frontend/
├── index.html
├── vite.config.ts          # dev server + /api proxy to :8000
├── src/
│   ├── main.tsx            # entry; wraps App in AuthProvider
│   ├── App.tsx             # auth gate: AuthPage vs ChatPage
│   ├── types.ts            # shapes mirrored from api/user/schemas.py
│   ├── storage.ts          # localStorage helpers (session + threads)
│   ├── api/
│   │   ├── client.ts       # fetch wrapper (Token auth, refresh, errors)
│   │   ├── auth.ts         # register / login
│   │   └── chat.ts         # createSession / sendMessage / fetchThreads
│   ├── context/
│   │   └── AuthContext.tsx # session state + login/register/logout
│   ├── hooks/
│   │   └── useChats.ts     # thread list, new chat, send, retry, persistence
│   ├── pages/
│   │   ├── AuthPage.tsx    # login / register form
│   │   └── ChatPage.tsx    # sidebar + chat window
│   └── components/
│       ├── Sidebar.tsx     # new chat + previous chats + logout
│       └── ChatWindow.tsx  # message list + composer
└── src/index.css           # all styles
```
