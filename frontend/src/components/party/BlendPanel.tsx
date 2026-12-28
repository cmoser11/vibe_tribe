"use client";

import { useMemo, useState } from "react";

import { Badge, Button, Card, ErrorNote, providerTone } from "@/components/ui";
import {
  api,
  errorMessage,
  PROVIDER_LABEL,
  type Party,
  type PartyEntry,
  type PartyMember,
  type Provider,
} from "@/lib/api/client";

type Stats = { resolved: number; resolve_failed: number; unplayable_dropped: number; quota_hit: string[] };

function formatDuration(ms: number | null | undefined): string {
  if (!ms) return "";
  const s = Math.round(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export function BlendPanel({
  party,
  me,
  onParty,
}: {
  party: Party;
  me: PartyMember;
  onParty: (p: Party) => void;
}) {
  const isHost = party.me?.is_host ?? false;
  const [length, setLength] = useState(party.blend?.length ?? 40);
  const [playableOnly, setPlayableOnly] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [stats, setStats] = useState<Stats | null>(null);
  const [exported, setExported] = useState<{ url: string; provider: string; skipped: number } | null>(null);

  const names = useMemo(
    () => Object.fromEntries(party.members.map((m) => [m.id, m.display_name])),
    [party.members],
  );
  const openProviders = party.open_providers ?? [];
  // Open services (Audius) play for everyone, so only songs from them need no lender.
  const openSongs = party.members.some((m) =>
    m.contributions.some((c) => openProviders.includes(c.provider)),
  );
  const anyLending = party.members.some((m) => m.lent_providers.length > 0) || openProviders.length > 0;
  const totalTracks = party.members.reduce((n, m) => n + m.track_count, 0);
  const entries = party.blend?.entries ?? [];
  const active = entries.filter((e) => !e.vetoed);
  const runtime = active.reduce((n, e) => n + (e.duration_ms ?? 0), 0);
  const code = party.code;

  async function generate() {
    setBusy("generate");
    setError(null);
    setExported(null);
    const { data, error: err } = await api.POST("/parties/{code}/blend", {
      params: { path: { code } },
      body: { length, require_playable: playableOnly },
    });
    setBusy(null);
    if (data) {
      onParty(data.party);
      setStats(data.stats);
    } else setError(errorMessage(err));
  }

  async function patch(body: { order?: string[]; veto?: Record<string, boolean> }, key: string) {
    setBusy(key);
    setError(null);
    const { data, error: err } = await api.PATCH("/parties/{code}/blend", { params: { path: { code } }, body });
    setBusy(null);
    if (data) onParty(data);
    else setError(errorMessage(err));
  }

  function move(entry: PartyEntry, delta: -1 | 1) {
    const ids = entries.map((e) => e.id);
    const i = ids.indexOf(entry.id);
    const j = i + delta;
    if (j < 0 || j >= ids.length) return;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    void patch({ order: ids }, `move-${entry.id}`);
  }

  async function exportTo(provider: Provider) {
    setBusy(`export-${provider}`);
    setError(null);
    const { data, error: err } = await api.POST("/parties/{code}/blend/export", {
      params: { path: { code } },
      body: { provider },
    });
    setBusy(null);
    if (data) setExported({ url: data.url, provider, skipped: data.skipped });
    else setError(errorMessage(err));
  }

  return (
    <Card
      title="The blend"
      action={
        party.blend && (
          <span className="text-xs opacity-60">
            {active.length} songs
            {runtime > 0 && ` · ${Math.round(runtime / 60000)} min`}
          </span>
        )
      }
    >
      {isHost ? (
        <div className="mb-5 flex flex-wrap items-end gap-4 rounded-xl bg-black/[.03] p-4 dark:bg-white/[.05]">
          <label className="text-sm">
            <div className="mb-1 opacity-70">Length: {length} songs</div>
            <input
              type="range"
              min={5}
              max={150}
              step={5}
              value={length}
              onChange={(e) => setLength(Number(e.target.value))}
              aria-label="Playlist length"
            />
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={playableOnly} onChange={(e) => setPlayableOnly(e.target.checked)} />
            Only songs we can play
          </label>
          <Button
            variant="primary"
            className="ml-auto"
            disabled={!!busy || totalTracks === 0 || (playableOnly && !anyLending)}
            onClick={generate}
          >
            {busy === "generate" ? "Blending…" : party.blend ? "Re-blend" : "Generate blend"}
          </Button>
          {totalTracks === 0 && <p className="w-full text-xs opacity-60">Waiting for people to add music.</p>}
          {totalTracks > 0 &&
            playableOnly &&
            openProviders.length > 0 &&
            !party.members.some((m) => m.lent_providers.length > 0) && (
              <p className="w-full text-xs opacity-60">
                {openSongs
                  ? "Audius songs play for everyone. "
                  : "Nobody is lending Spotify or YouTube, so only songs we can find on Audius will play. "}
                Lend a service to play the rest.
              </p>
            )}
          {totalTracks > 0 && playableOnly && !anyLending && (
            <p className="w-full text-xs opacity-60">
              Someone needs to connect Spotify or YouTube and tick &ldquo;Play party music through my…&rdquo;, or
              untick &ldquo;Only songs we can play&rdquo; to build an export-only playlist.
            </p>
          )}
        </div>
      ) : (
        !party.blend && <p className="text-sm opacity-60">The host will generate the playlist once everyone&apos;s added music.</p>
      )}

      {stats && (stats.resolved > 0 || stats.unplayable_dropped > 0 || stats.quota_hit.length > 0) && (
        <p className="mb-3 text-xs opacity-70">
          {stats.resolved > 0 && `Found ${stats.resolved} song${stats.resolved === 1 ? "" : "s"} on other services`}
          {stats.unplayable_dropped > 0 && ` · ${stats.unplayable_dropped} couldn't be played and were left out`}
          {stats.quota_hit.length > 0 && ` · ${stats.quota_hit.join(", ")} quota reached, try again later`}
        </p>
      )}

      {entries.length > 0 && (
        <ol className="divide-y divide-black/5 rounded-xl border border-black/10 dark:divide-white/10 dark:border-white/15">
          {entries.map((e, i) => (
            <li key={e.id} className={`flex items-center gap-3 px-3 py-2.5 text-sm ${e.vetoed ? "opacity-40" : ""}`}>
              <span className="w-6 text-right tabular-nums opacity-40">{i + 1}</span>
              <div className="min-w-0 flex-1">
                <div className={`truncate font-medium ${e.vetoed ? "line-through" : ""}`}>{e.title}</div>
                <div className="truncate text-xs opacity-60">
                  {e.artists.join(", ")} · from {e.owners.map((o) => names[o] ?? "?").join(", ")}
                </div>
              </div>
              <span className="hidden text-xs tabular-nums opacity-50 sm:block">{formatDuration(e.duration_ms)}</span>
              {e.provider ? (
                <Badge tone={providerTone(e.provider)}>
                  {PROVIDER_LABEL[e.provider]}
                  {e.lender_member_id && names[e.lender_member_id] ? ` · ${names[e.lender_member_id]}` : ""}
                </Badge>
              ) : (
                <Badge>not playable</Badge>
              )}
              {isHost && (
                <div className="flex items-center">
                  <Button variant="ghost" className="px-1.5 py-1" disabled={!!busy || i === 0} onClick={() => move(e, -1)} aria-label="Move up">
                    ↑
                  </Button>
                  <Button
                    variant="ghost"
                    className="px-1.5 py-1"
                    disabled={!!busy || i === entries.length - 1}
                    onClick={() => move(e, 1)}
                    aria-label="Move down"
                  >
                    ↓
                  </Button>
                  <Button
                    variant="ghost"
                    className="px-2 py-1 text-xs"
                    disabled={!!busy}
                    onClick={() => patch({ veto: { [e.id]: !e.vetoed } }, `veto-${e.id}`)}
                  >
                    {e.vetoed ? "Restore" : "Skip"}
                  </Button>
                </div>
              )}
            </li>
          ))}
        </ol>
      )}

      {party.blend && me.linked_providers.length > 0 && (
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <span className="text-sm opacity-60">Save to:</span>
          {(me.linked_providers as Provider[]).map((p) => (
            <Button key={p} disabled={!!busy} onClick={() => exportTo(p)}>
              {busy === `export-${p}` ? "Saving…" : PROVIDER_LABEL[p]}
            </Button>
          ))}
        </div>
      )}
      {exported && (
        <p className="mt-2 text-sm">
          Saved to {PROVIDER_LABEL[exported.provider]}:{" "}
          <a href={exported.url} target="_blank" rel="noreferrer" className="underline">
            open playlist
          </a>
          {exported.skipped > 0 && ` (${exported.skipped} songs weren't found there)`}
        </p>
      )}
      <div className="mt-3">
        <ErrorNote message={error} />
      </div>
    </Card>
  );
}
