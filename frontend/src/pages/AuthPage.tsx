import { useState } from "react";
import type { FormEvent } from "react";
import BotMark from "../components/BotMark";
import { useAuth } from "../context/AuthContext";

type Mode = "login" | "register";

export default function AuthPage() {
  const { login, register } = useAuth();
  const [mode, setMode] = useState<Mode>("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const isRegister = mode === "register";

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (isRegister && password !== confirm) {
      setError("Passwords don't match.");
      return;
    }
    setBusy(true);
    try {
      await (isRegister ? register : login)(email.trim(), password);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  }

  function switchMode() {
    setMode(isRegister ? "login" : "register");
    setError(null);
    setConfirm("");
  }

  return (
    <main className="auth">
      <form className="auth-card" onSubmit={onSubmit} noValidate={false}>
        <div className="auth-hero">
          <BotMark size={96} badge blink />
        </div>
        <h1>
          {isRegister ? (
            <>
              Meet <span className="grad-text">Otto</span>
            </>
          ) : (
            <>
              Welcome <span className="grad-text">back</span>
            </>
          )}
        </h1>
        <p className="muted">
          {isRegister ? "Create an account to start chatting." : "Log in to pick up where you left off."}
        </p>

        <label>
          Email
          <input
            type="email"
            autoComplete="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            autoFocus
          />
        </label>
        <label>
          Password
          <input
            type="password"
            autoComplete={isRegister ? "new-password" : "current-password"}
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        {isRegister && (
          <label>
            Confirm password
            <input
              type="password"
              autoComplete="new-password"
              required
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
            />
          </label>
        )}

        {error && (
          <div className="form-error" role="alert">
            {error}
          </div>
        )}

        <button type="submit" className="btn-primary" disabled={busy}>
          {busy ? "Please wait…" : isRegister ? "Create account" : "Log in"}
        </button>

        <p className="muted switch">
          {isRegister ? "Already have an account?" : "No account yet?"}{" "}
          <button type="button" className="link" onClick={switchMode}>
            {isRegister ? "Log in" : "Register"}
          </button>
        </p>
      </form>
    </main>
  );
}
