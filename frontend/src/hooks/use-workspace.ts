"use client";
import { useCallback, useEffect, useState } from "react";
import {
  ApiClient,
  ApiError,
  type Account,
  type Job,
  type Worker,
} from "@/lib/api";
/** The server asks for its password or PIN: this request was refused until the person signs in. */
function signInNeeded(e: unknown) {
  return e instanceof ApiError && e.status === 401 && e.code === "SIGN_IN_REQUIRED";
}
export function useWorkspace() {
  const [api] = useState(() => new ApiClient()),
    [account, setAccount] = useState<Account | null>(null),
    [needsSignIn, setNeedsSignIn] = useState(false),
    [loading, setLoading] = useState(true);
  const [jobs, setJobs] = useState<Job[]>([]),
    [workers, setWorkers] = useState<Worker[]>([]),
    [error, setError] = useState("");
  const handleError = useCallback(
    (e: unknown) => {
      if (signInNeeded(e)) {
        // The session ended (it expired, the password changed or the server restarted).
        api.csrf = "";
        setAccount(null);
        setJobs([]);
        setNeedsSignIn(true);
        setError(e instanceof Error ? e.message : "");
        return;
      }
      setError(e instanceof Error ? e.message : "The service is unavailable.");
    },
    [api],
  );
  const signIn = useCallback(
    async (password: string) => {
      const user = await api.login(password);
      setError("");
      setNeedsSignIn(false);
      setAccount(user);
    },
    [api],
  );
  const signOut = useCallback(async () => {
    try {
      await api.logout();
    } catch {
      // Signed out on this page either way: the server forgets the session when it restarts.
    }
    api.csrf = "";
    setAccount(null);
    setJobs([]);
    setWorkers([]);
    setError("");
    setNeedsSignIn(true);
  }, [api]);
  const refresh = useCallback(
    async (signal?: AbortSignal) => {
      const session = api.csrf;
      try {
        const [j, w] = await Promise.allSettled([
          api.jobs(signal),
          api.workers(signal),
        ]);
        if (signal?.aborted || !session || api.csrf !== session) return;
        if (j.status === "fulfilled") setJobs(j.value);
        if (w.status === "fulfilled") setWorkers(w.value);
        const failed = [j, w].find((r) => r.status === "rejected");
        if (failed) handleError(failed.reason);
        else setError("");
      } catch (e) {
        if (signal?.aborted || api.csrf !== session) return;
        handleError(e);
      }
    },
    [api, handleError],
  );
  useEffect(() => {
    const ctrl = new AbortController();
    api
      .me(ctrl.signal)
      .then((u) => {
        if (!ctrl.signal.aborted) setAccount(u);
      })
      .catch((e) => {
        if (ctrl.signal.aborted) return;
        if (signInNeeded(e)) setNeedsSignIn(true);
        else handleError(e);
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });
    return () => ctrl.abort();
  }, [api, handleError]);
  useEffect(() => {
    if (!account) return;
    const ctrl = new AbortController();
    let busy = false;
    async function tick() {
      if (busy || document.hidden) return;
      busy = true;
      try {
        await refresh(ctrl.signal);
      } finally {
        busy = false;
      }
    }
    void tick();
    const timer = setInterval(tick, 5000);
    const wake = () => {
      if (!document.hidden) void tick();
    };
    document.addEventListener("visibilitychange", wake);
    return () => {
      ctrl.abort();
      clearInterval(timer);
      document.removeEventListener("visibilitychange", wake);
    };
  }, [account, refresh]);
  return {
    api,
    account,
    setAccount,
    needsSignIn,
    signIn,
    signOut,
    loading,
    jobs,
    workers,
    error,
    setError,
    refresh,
    handleError,
  };
}
