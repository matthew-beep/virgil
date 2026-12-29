"use client";

import { useRef, useState, type FormEvent } from "react";

import { useApiTokens, useCreateApiToken, useRevokeApiToken } from "@/hooks/useApiTokens";
import { errorText, type ApiTokenCreated } from "@/lib/api";
import { formatWhen } from "@/lib/format/formatWhen";

import {
  AlertDialog,
  AlertDialogActions,
  AlertDialogClose,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogTitle,
} from "@/components/ui/AlertDialog";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import CopyButton from "@/components/ui/CopyButton";

// Settings → API tokens: what Claude Code sends to use Virgil over MCP
// (docs/specs/"MCP Server.md" §6). Only a hash of each token is stored, so a
// token is shown once, right after it's made; Regenerate swaps it for a new one.
export default function ApiTokens() {
  const tokens = useApiTokens();
  const create = useCreateApiToken();
  const revoke = useRevokeApiToken();
  const [name, setName] = useState("");
  const [made, setMade] = useState<ApiTokenCreated | null>(null);
  const [pendingAction, setPendingAction] = useState<
    { kind: "regenerate"; name: string } | { kind: "revoke"; id: string; name: string } | null
  >(null);
  const nameField = useRef<HTMLInputElement>(null);

  const make = (tokenName: string) =>
    create.mutate(tokenName, {
      onSuccess: (token) => {
        setMade(token);
        setName("");
      },
    });

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    // Pressed with no name: point at the field rather than doing nothing.
    if (name.trim()) make(name.trim());
    else nameField.current?.focus();
  };

  const confirmAction = () => {
    if (!pendingAction) return;
    if (pendingAction.kind === "regenerate") {
      make(pendingAction.name);
    } else {
      const { id } = pendingAction;
      revoke.mutate(id, { onSuccess: () => setMade((m) => (m?.id === id ? null : m)) });
    }
    setPendingAction(null);
  };

  const list = tokens.data ?? [];
  const error = create.error ?? revoke.error;

  return (
    <section className="section settings-section" aria-labelledby="api-tokens">
      <div className="section-head">
        <h2 className="section-title" id="api-tokens">
          API tokens
        </h2>
        <span className="status-line">{tokens.isSuccess ? `${list.length} active` : ""}</span>
      </div>
      <Card className="settings-card">
        {made && <NewToken token={made} onDone={() => setMade(null)} />}

        {tokens.isPending && <p className="settings-row settings-description">Loading tokens…</p>}
        {tokens.isError && <p className="settings-row settings-description">Couldn’t load tokens: {tokens.error.message}</p>}
        {tokens.isSuccess && list.length === 0 && (
          <p className="settings-row settings-description">No tokens yet. Make one for each program that connects, such as Claude Code.</p>
        )}

        {list.map((t) => (
          <div className="settings-row" key={t.id}>
            <span className="settings-text">
              <span className="settings-title">{t.name}</span>
              <span className="settings-description">
                <code className="token-prefix">{t.prefix}…</code> · made {formatWhen(t.created_at)} ·{" "}
                {t.last_used_at ? `last used ${formatWhen(t.last_used_at)}` : "never used"}
              </span>
            </span>
            <span className="token-actions">
              <Button onClick={() => setPendingAction({ kind: "regenerate", name: t.name })} disabled={create.isPending}>
                Regenerate
              </Button>
              <Button variant="ghost" onClick={() => setPendingAction({ kind: "revoke", id: t.id, name: t.name })} disabled={revoke.isPending}>
                Revoke
              </Button>
            </span>
          </div>
        ))}

        <form className="settings-row stacked" onSubmit={onSubmit}>
          <label className="settings-text" htmlFor="token-name">
            <span className="settings-title">New token</span>
            <span className="settings-description">Name it for where it goes. Making one with an existing name replaces that token.</span>
          </label>
          <span className="token-new">
            <input
              id="token-name"
              ref={nameField}
              className="token-input"
              type="text"
              placeholder="MacBook Claude Code"
              maxLength={100}
              autoComplete="off"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            <Button type="submit" variant="primary" disabled={create.isPending}>
              {create.isPending ? "Making…" : "Make token"}
            </Button>
          </span>
          {error && <span className="settings-description token-error">{errorText(error)}</span>}
        </form>
      </Card>

      <AlertDialog open={!!pendingAction} onOpenChange={(open) => !open && setPendingAction(null)}>
        <AlertDialogContent>
          <AlertDialogTitle>
            {pendingAction?.kind === "regenerate"
              ? `Regenerate “${pendingAction.name}”?`
              : `Revoke “${pendingAction?.name ?? ""}”?`}
          </AlertDialogTitle>
          <AlertDialogDescription>
            {pendingAction?.kind === "regenerate"
              ? "The current token stops working right away and will be replaced with a new one."
              : "Anything using this token stops working immediately."}
          </AlertDialogDescription>
          <AlertDialogActions>
            <AlertDialogClose render={<Button />}>Cancel</AlertDialogClose>
            <Button variant={pendingAction?.kind === "revoke" ? "danger" : "primary"} onClick={confirmAction}>
              {pendingAction?.kind === "regenerate" ? "Regenerate" : "Revoke"}
            </Button>
          </AlertDialogActions>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  );
}

function NewToken({ token, onDone }: { token: ApiTokenCreated; onDone: () => void }) {
  return (
    <div className="settings-row stacked token-made" role="status">
      <span className="settings-text">
        <span className="settings-title">
          {token.replaced ? "Regenerated" : "Made"} “{token.name}”
        </span>
        <span className="settings-description">
          Copy it now: it won’t be shown again.{token.replaced ? " The old one no longer works." : ""}
        </span>
      </span>
      <code className="token-value">{token.token}</code>
      <span className="token-actions">
        <CopyButton text={token.token} />
        <Button variant="ghost" onClick={onDone}>
          Done
        </Button>
      </span>
    </div>
  );
}
