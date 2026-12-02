"use client";
import { useState } from "react";
import { KeyRound, Loader2 } from "lucide-react";
import { Button } from "./ui/button";
import { Input, Label } from "./ui/input";
/** The server's password or PIN, asked before the workspace opens (one for everyone, no accounts). */
export function SignIn({
  onSignIn,
  notice,
}: {
  onSignIn: (password: string) => Promise<void>;
  notice?: string;
}) {
  const [password, setPassword] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!password || busy) return;
    setBusy(true);
    setError("");
    try {
      await onSignIn(password);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed. Please try again.");
      setPassword("");
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="mx-auto max-w-md rounded-2xl border border-border bg-background px-6 py-12 sm:px-10">
      <KeyRound className="mb-5 size-9 text-primary" />
      <h2 className="mb-2 text-xl font-semibold">Sign in to TransformX</h2>
      <p className="mb-6 text-sm leading-6 text-muted-foreground">
        Enter the password or PIN for this server. Your administrator can tell you what it is.
      </p>
      <form onSubmit={submit} className="grid gap-3">
        <Label htmlFor="tx-password">Password or PIN</Label>
        <Input
          id="tx-password"
          type="password"
          autoComplete="current-password"
          autoFocus
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          aria-invalid={error ? true : undefined}
          aria-describedby={error || notice ? "tx-password-message" : undefined}
        />
        {(error || notice) && (
          <p id="tx-password-message" role="alert" className="mb-0 text-sm text-destructive">
            {error || notice}
          </p>
        )}
        <Button type="submit" disabled={!password || busy} className="mt-2">
          {busy && <Loader2 className="animate-spin" />}
          Sign in
        </Button>
      </form>
    </section>
  );
}
