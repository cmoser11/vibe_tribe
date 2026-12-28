"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import {
  Badge,
  Button,
  Card,
  ErrorNote,
  inputClass,
  providerTone,
} from "@/components/ui";
import {
  api,
  API_URL,
  errorMessage,
  PROVIDER_LABEL,
  type Me,
  type Provider,
} from "@/lib/api/client";

/** Your account: connected services, your data, and deleting everything. */
export function SettingsView() {
  const router = useRouter();
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let stale = false;
    void api.GET("/auth/me").then(({ data }) => {
      if (!stale) setMe(data ?? null);
    });
    return () => {
      stale = true;
    };
  }, []);

  async function unlink(provider: Provider) {
    setBusy(provider);
    setError(null);
    const { error: err } = await api.DELETE("/auth/accounts/{provider}", {
      params: { path: { provider } },
    });
    setBusy(null);
    if (err) return setError(errorMessage(err));
    setMe((m) =>
      m
        ? { ...m, accounts: m.accounts.filter((a) => a.provider !== provider) }
        : m,
    );
  }

  async function deleteAccount() {
    setBusy("delete");
    setError(null);
    const { error: err } = await api.DELETE("/auth/me");
    setBusy(null);
    if (err) return setError(errorMessage(err));
    router.push("/");
  }

  if (me === undefined)
    return <p className="py-16 text-center text-sm opacity-60">Loading…</p>;

  return (
    <div className="space-y-6">
      <header>
        <Link href="/" className="text-sm opacity-60 hover:opacity-100">
          Vibe Tribe
        </Link>
        <h1 className="text-3xl font-semibold tracking-tight">Settings</h1>
      </header>

      {me === null ? (
        <p className="opacity-70">
          You&apos;re not signed in. Host or join a party, or connect a music
          service, and your settings will appear here.
        </p>
      ) : (
        <>
          <Card title="Connected services">
            {me.accounts.length === 0 ? (
              <p className="text-sm opacity-70">
                No services connected. You can connect them from any party.
              </p>
            ) : (
              <ul className="space-y-2">
                {me.accounts.map((a) => (
                  <li
                    key={a.provider}
                    className="flex items-center gap-3 text-sm"
                  >
                    <Badge tone={providerTone(a.provider)}>
                      {PROVIDER_LABEL[a.provider] ?? a.provider}
                    </Badge>
                    <span className="flex-1 truncate opacity-70">
                      {a.provider_user_id}
                    </span>
                    <Button
                      disabled={!!busy}
                      onClick={() => unlink(a.provider as Provider)}
                    >
                      {busy === a.provider ? "Disconnecting…" : "Disconnect"}
                    </Button>
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-3 text-xs opacity-60">
              Disconnecting deletes our copy of your sign-in. For YouTube it
              also revokes our access; for Spotify, remove the app at
              spotify.com/account/apps too.
            </p>
          </Card>

          <Card title="Your data">
            <div className="space-y-3 text-sm">
              <p className="opacity-80">
                Download everything Vibe Tribe holds about you: your parties and
                the songs you added, connected services (without sign-in
                tokens), your matchmaking profile and invites.
              </p>
              <a
                href={`${API_URL}/auth/me/export`}
                className="inline-block rounded-full border border-black/15 px-4 py-2 font-medium hover:bg-black/[.04] dark:border-white/20 dark:hover:bg-white/[.06]"
              >
                Download my data
              </a>
              <p className="opacity-70">
                Matchmaking profile: manage it on{" "}
                <Link href="/tribe" className="underline">
                  Find your tribe
                </Link>
                .
              </p>
            </div>
          </Card>

          <Card title="Delete account">
            <div className="space-y-3 text-sm">
              <p className="opacity-80">
                This deletes your account, connected services, the music
                you&apos;ve added to parties, your matchmaking profile and
                invites. Parties you host pass to another member, or are deleted
                if you&apos;re the only one. This can&apos;t be undone.
              </p>
              <input
                className={inputClass}
                placeholder='Type "delete" to confirm'
                value={confirm}
                onChange={(e) => setConfirm(e.target.value)}
                aria-label="Type delete to confirm"
              />
              <Button
                className="bg-red-600 text-white hover:bg-red-700"
                disabled={!!busy || confirm.trim().toLowerCase() !== "delete"}
                onClick={deleteAccount}
              >
                {busy === "delete" ? "Deleting…" : "Delete my account"}
              </Button>
            </div>
          </Card>
        </>
      )}
      <ErrorNote message={error} />
    </div>
  );
}
