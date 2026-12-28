"use client";

import { useState } from "react";

import { AudiusPicker } from "@/components/party/AudiusPicker";
import { Badge, Button, Card, ErrorNote, inputClass, providerTone } from "@/components/ui";
import {
  api,
  errorMessage,
  loginUrl,
  PROVIDER_LABEL,
  PROVIDERS,
  type Party,
  type PartyMember,
  type Playlist,
  type Provider,
} from "@/lib/api/client";

/** Everything about the current member's own music: connect, add, lend. */
export function MyMusic({ party, me, onChange }: { party: Party; me: PartyMember; onChange: () => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [paste, setPaste] = useState("");
  const [playlists, setPlaylists] = useState<{ provider: Provider; items: Playlist[] } | null>(null);
  const returnTo = `/party/${party.code}`;
  const code = party.code;

  async function run<T extends { error?: unknown }>(key: string, fn: () => Promise<T>) {
    setBusy(key);
    setError(null);
    setNotice(null);
    const res = await fn().catch((e: unknown) => ({ error: e }) as T);
    setBusy(null);
    if (res.error) setError(errorMessage(res.error));
    else onChange();
    return res;
  }

  const addLibrary = (provider: Provider) =>
    run(`lib-${provider}`, () =>
      api.POST("/parties/{code}/contributions", {
        params: { path: { code } },
        body: { source: "library", provider },
      }),
    );

  const addPlaylist = (provider: Provider, p: Playlist) =>
    run(`pl-${p.id}`, () =>
      api.POST("/parties/{code}/contributions", {
        params: { path: { code } },
        body: { source: "playlist", provider, playlist_id: p.id, playlist_name: p.name },
      }),
    );

  async function showPlaylists(provider: Provider) {
    if (playlists?.provider === provider) return setPlaylists(null);
    setBusy(`list-${provider}`);
    setError(null);
    const { data, error: err } = await api.GET("/services/{provider}/playlists", {
      params: { path: { provider } },
    });
    setBusy(null);
    if (data) setPlaylists({ provider, items: data });
    else setError(errorMessage(err));
  }

  async function addPaste() {
    const res = await run("paste", () =>
      api.POST("/parties/{code}/contributions", {
        params: { path: { code } },
        body: { source: "manual", text: paste },
      }),
    );
    if (res.data) {
      const rejected = res.data.rejected_lines;
      setPaste(rejected.join("\n"));
      if (rejected.length) setNotice(`Couldn't read ${rejected.length} line(s). Use "Artist - Title" and try again.`);
    }
  }

  const toggleLend = (provider: Provider) => {
    const lent = new Set(me.lent_providers as Provider[]);
    if (lent.has(provider)) lent.delete(provider);
    else lent.add(provider);
    return run(`lend-${provider}`, () =>
      api.PUT("/parties/{code}/me", { params: { path: { code } }, body: { lent_providers: [...lent] } }),
    );
  };

  const togglePremium = (provider: Provider) =>
    run(`prem-${provider}`, () =>
      api.PATCH("/auth/accounts/{provider}", {
        params: { path: { provider } },
        body: { has_premium: !me.premium_providers.includes(provider) },
      }),
    );

  return (
    <Card title="Your music">
      <div className="space-y-5">
        <div className="grid gap-3 sm:grid-cols-2">
          {PROVIDERS.map((provider) => {
            const linked = me.linked_providers.includes(provider);
            const name = PROVIDER_LABEL[provider];
            return (
              <div key={provider} className="rounded-xl border border-black/10 p-4 dark:border-white/15">
                <div className="mb-3 flex items-center justify-between">
                  <Badge tone={providerTone(provider)}>{name}</Badge>
                  {linked && <span className="text-xs opacity-60">Connected</span>}
                </div>
                {!linked ? (
                  <a
                    href={loginUrl(provider, returnTo)}
                    className="block rounded-full border border-black/15 px-4 py-2 text-center text-sm font-medium hover:bg-black/[.04] dark:border-white/20 dark:hover:bg-white/[.06]"
                  >
                    Connect {name}
                  </a>
                ) : (
                  <div className="space-y-2">
                    <div className="flex flex-wrap gap-2">
                      <Button disabled={!!busy} onClick={() => addLibrary(provider)}>
                        {busy === `lib-${provider}`
                          ? "Adding…"
                          : provider === "youtube"
                            ? "Add liked music"
                            : "Add library"}
                      </Button>
                      <Button disabled={!!busy} onClick={() => showPlaylists(provider)}>
                        {busy === `list-${provider}` ? "Loading…" : "Pick playlists"}
                      </Button>
                    </div>
                    <label className="flex items-center gap-2 text-sm">
                      <input
                        type="checkbox"
                        checked={me.lent_providers.includes(provider)}
                        disabled={!!busy}
                        onChange={() => toggleLend(provider)}
                      />
                      Play party music through my {name}
                    </label>
                    <label className="flex items-center gap-2 text-sm opacity-80">
                      <input
                        type="checkbox"
                        checked={me.premium_providers.includes(provider)}
                        disabled={!!busy}
                        onChange={() => togglePremium(provider)}
                      />
                      I have {name} Premium
                    </label>
                  </div>
                )}
              </div>
            );
          })}
        </div>

        {playlists && (
          <div className="rounded-xl border border-black/10 p-3 dark:border-white/15">
            <div className="mb-2 text-sm font-medium">{PROVIDER_LABEL[playlists.provider]} playlists</div>
            {playlists.items.length === 0 && <p className="text-sm opacity-60">No playlists found.</p>}
            <ul className="max-h-64 divide-y divide-black/5 overflow-y-auto dark:divide-white/10">
              {playlists.items.map((p) => {
                const added = me.contributions.some((c) => c.label === p.name && c.source === "playlist");
                return (
                  <li key={p.id} className="flex items-center gap-3 py-2 text-sm">
                    <div className="min-w-0 flex-1">
                      <div className="truncate">{p.name}</div>
                      <div className="text-xs opacity-60">{p.track_count} songs</div>
                    </div>
                    <Button
                      variant={added ? "ghost" : "secondary"}
                      disabled={!!busy}
                      onClick={() => addPlaylist(playlists.provider, p)}
                    >
                      {busy === `pl-${p.id}` ? "Adding…" : added ? "Re-add" : "Add"}
                    </Button>
                  </li>
                );
              })}
            </ul>
          </div>
        )}

        <AudiusPicker code={code} onChange={onChange} />

        <div>
          <div className="mb-2 text-sm font-medium">No account? Paste songs</div>
          <textarea
            className={`${inputClass} h-28 font-mono text-xs`}
            placeholder={"Artist - Title\nTame Impala - Let It Happen\nPhoebe Bridgers - Kyoto"}
            value={paste}
            onChange={(e) => setPaste(e.target.value)}
            aria-label="Paste songs, one Artist - Title per line"
          />
          <Button className="mt-2" disabled={!!busy || !paste.trim()} onClick={addPaste}>
            {busy === "paste" ? "Adding…" : "Add pasted songs"}
          </Button>
        </div>

        {me.contributions.length > 0 && (
          <div>
            <div className="mb-2 text-sm font-medium">You&apos;ve added</div>
            <ul className="space-y-1">
              {me.contributions.map((c) => (
                <li key={c.id} className="flex items-center gap-2 text-sm">
                  <Badge tone={providerTone(c.provider)}>{PROVIDER_LABEL[c.provider] ?? c.provider}</Badge>
                  <span className="flex-1 truncate">{c.label}</span>
                  <span className="text-xs opacity-60">{c.track_count} songs</span>
                  <Button
                    variant="ghost"
                    className="px-2 py-1"
                    disabled={!!busy}
                    aria-label={`Remove ${c.label}`}
                    onClick={() =>
                      run(`rm-${c.id}`, () =>
                        api.DELETE("/parties/{code}/contributions/{contribution_id}", {
                          params: { path: { code, contribution_id: c.id } },
                        }),
                      )
                    }
                  >
                    ✕
                  </Button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {notice && <p className="text-sm text-amber-600">{notice}</p>}
        <ErrorNote message={error} />
      </div>
    </Card>
  );
}
