import { useState } from "react";
import type { FormEvent } from "react";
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
        <div className="brand">
          <span className="brand-mark" aria-hidden>O</span>
          <span>Otto</span>
        </div>
        <h1>{isRegister ? "Create an account" : "Welcome back"}</h1>
        <p className="muted">{isRegister ? "Sign up to start chatting." : "Log in to continue."}</p>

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
