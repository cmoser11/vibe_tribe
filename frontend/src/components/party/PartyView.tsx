"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { BlendPanel } from "@/components/party/BlendPanel";
import { JoinForm } from "@/components/party/JoinForm";
import { ListingCard } from "@/components/party/ListingCard";
import { MyMusic } from "@/components/party/MyMusic";
import { ShareCard } from "@/components/party/ShareCard";
import { useParty } from "@/components/party/useParty";

import { Badge, Button, Card, ErrorNote, providerTone } from "@/components/ui";
import { api, errorMessage, PROVIDER_LABEL, type Party } from "@/lib/api/client";

export function PartyView() {
  const { code } = useParams<{ code: string }>();
  const { party, setParty, error, connected, refresh } = useParty(code.toUpperCase());

  if (error && !party) {
    return (
      <div className="mx-auto max-w-md py-16 text-center">
        <p className="text-lg font-medium">{error}</p>
        <Link href="/" className="mt-4 inline-block text-sm underline">
          Back home
        </Link>
      </div>
    );
  }
  if (!party) return <p className="py-16 text-center text-sm opacity-60">Loading party…</p>;
  if (!party.me) return <JoinForm party={party} onJoined={setParty} />;

  const me = party.members.find((m) => m.id === party.me?.member_id);
  if (!me) return null;

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <Link href="/" className="text-sm opacity-60 hover:opacity-100">
            Vibe Tribe
          </Link>
          <h1 className="text-3xl font-semibold tracking-tight">{party.name}</h1>
        </div>
        <div className="flex items-center gap-3">
          {party.me.is_host && <Badge tone="accent">You&apos;re hosting</Badge>}
          <Link
            href={`/party/${party.code}/discover`}
            className="rounded-full border border-black/15 px-4 py-2 text-sm font-medium hover:bg-black/[.04] dark:border-white/20 dark:hover:bg-white/[.06]"
          >
            Discover
          </Link>
          {party.me.is_host && party.blend && (
            <Link
              href={`/party/${party.code}/play`}
              className="rounded-full bg-foreground px-4 py-2 text-sm font-medium text-background hover:opacity-90"
            >
              Open the player
            </Link>
          )}
        </div>
      </header>

      {party.status === "ended" && (
        <p className="rounded-2xl bg-black/[.05] px-5 py-3 text-sm dark:bg-white/[.07]">
          This party has ended. Nobody&apos;s account is being lent any more, and it&apos;ll be deleted 90 days after
          it was created.
        </p>
      )}
      <NowPlaying party={party} />

      <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
        <div className="space-y-6">
          <MyMusic party={party} me={me} onChange={refresh} />
          <BlendPanel party={party} me={me} onParty={setParty} />
        </div>
        <div className="space-y-6">
          <ShareCard code={party.code} listeners={party.listeners} connected={connected} />
          {party.me.is_host && party.status !== "ended" && <ListingCard party={party} onChange={refresh} />}
          {party.me.is_host && party.status !== "ended" && <EndParty code={party.code} onEnded={setParty} />}
          <Card title={`Who's in (${party.members.length})`}>
            <ul className="space-y-3">
              {party.members.map((m) => (
                <li key={m.id} className="text-sm">
                  <div className="flex items-center gap-2">
                    <span className="font-medium">{m.display_name}</span>
                    {m.is_host && <Badge tone="accent">host</Badge>}
                    {m.id === me.id && <span className="text-xs opacity-50">you</span>}
                    <span className="ml-auto text-xs tabular-nums opacity-60">{m.track_count} songs</span>
                  </div>
                  {m.lent_providers.length > 0 && (
                    <div className="mt-1 flex flex-wrap gap-1">
                      {m.lent_providers.map((p) => (
                        <Badge key={p} tone={providerTone(p)}>
                          plays via {PROVIDER_LABEL[p]}
                          {m.premium_providers.includes(p) ? " Premium" : ""}
                        </Badge>
                      ))}
                    </div>
                  )}
                </li>
              ))}
            </ul>
          </Card>
        </div>
      </div>
    </div>
  );
}

function EndParty({ code, onEnded }: { code: string; onEnded: (p: Party) => void }) {
  const [sure, setSure] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function end() {
    const { data, error: err } = await api.POST("/parties/{code}/end", { params: { path: { code } } });
    if (data) onEnded(data);
    else setError(errorMessage(err));
  }
  return (
    <div className="text-sm">
      {sure ? (
        <div className="flex flex-wrap items-center gap-2">
          <span className="opacity-80">End for everyone? Lending stops and the player can&apos;t start again.</span>
          <Button className="bg-red-600 text-white hover:bg-red-700" onClick={end}>
            End party
          </Button>
          <Button variant="ghost" onClick={() => setSure(false)}>
            Cancel
          </Button>
        </div>
      ) : (
        <Button variant="ghost" className="px-0 opacity-70" onClick={() => setSure(true)}>
          End this party…
        </Button>
      )}
      <ErrorNote message={error} />
    </div>
  );
}

function NowPlaying({ party }: { party: Party }) {
  const np = party.now_playing;
  if (!np?.entry_id || np.status === "stopped") return null;
  const entry = party.blend?.entries.find((e) => e.id === np.entry_id);
  if (!entry) return null;
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-2xl bg-violet-500/10 px-5 py-3">
      <span className="text-xs font-semibold uppercase tracking-wide text-violet-700 dark:text-violet-300">
        {np.status === "paused" ? "Paused" : "Now playing"}
      </span>
      <span className="font-medium">{entry.title}</span>
      <span className="text-sm opacity-60">{entry.artists.join(", ")}</span>
      {np.provider && (
        <span className="ml-auto">
          <Badge tone={providerTone(np.provider)}>via {PROVIDER_LABEL[np.provider] ?? np.provider}</Badge>
        </span>
      )}
    </div>
  );
}
