import { useEffect, useState, type FormEvent } from "react";
import { RouterProvider } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { accessTokenKey, api } from "../lib/api";
import { router } from "./router";

export function App() {
  const queryClient = useQueryClient();
  const [state, setState] = useState<"loading" | "login" | "ready" | "error">("loading");
  const [token, setToken] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function checkAccess() {
    setState("loading");
    try {
      const status = await api.get<{ required: boolean }>("/auth/status");
      if (!status.required) {
        setState("ready");
        return;
      }
      if (!sessionStorage.getItem(accessTokenKey)) {
        setState("login");
        return;
      }
      await api.get("/auth/session");
      setState("ready");
    } catch (failure) {
      if ((failure as { status?: number }).status === 401) {
        sessionStorage.removeItem(accessTokenKey);
        setState("login");
      } else {
        setState("error");
      }
    }
  }

  useEffect(() => {
    void checkAccess();
    const requireLogin = () => {
      queryClient.clear();
      setState("login");
    };
    window.addEventListener("tia-julia-auth-required", requireLogin);
    return () => window.removeEventListener("tia-julia-auth-required", requireLogin);
  }, [queryClient]);

  async function login(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    sessionStorage.setItem(accessTokenKey, token.trim());
    try {
      await api.get("/auth/session");
      setToken("");
      setState("ready");
    } catch (failure) {
      sessionStorage.removeItem(accessTokenKey);
      setError(failure instanceof Error ? failure.message : "No se pudo verificar el acceso");
    } finally {
      setBusy(false);
    }
  }

  if (state === "ready") return <>
    {sessionStorage.getItem(accessTokenKey) && <button className="btn btn-secondary" onClick={() => {
      sessionStorage.removeItem(accessTokenKey);
      queryClient.clear();
      setState("login");
    }}>Cerrar sesión</button>}
    <RouterProvider router={router} />
  </>;
  return <main className="card" style={{ maxWidth: 480, margin: "8vh auto" }}>
    <h1 className="card-title">Acceso a Tía Julia</h1>
    {state === "loading" && <p role="status">Verificando acceso…</p>}
    {state === "error" && <><p role="alert">No se pudo verificar el acceso al servidor.</p><button className="btn btn-secondary" onClick={() => void checkAccess()}>Reintentar</button></>}
    {state === "login" && <form onSubmit={login} className="stack mt-3">
      <label className="field">Clave de acceso<input type="password" value={token} onChange={(event) => setToken(event.target.value)} required autoComplete="current-password" /></label>
      {error && <p role="alert" className="field-error">{error}</p>}
      <button className="btn btn-primary" disabled={busy || !token.trim()}>{busy ? "Verificando…" : "Ingresar"}</button>
    </form>}
  </main>;
}
