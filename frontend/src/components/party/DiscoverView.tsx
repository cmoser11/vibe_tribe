"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { Badge, Button, Card, ErrorNote } from "@/components/ui";
import { api, errorMessage, type Schemas } from "@/lib/api/client";
import { AudiusEngine } from "@/player/audiusEngine";

type Source = "audius" | "soundcloud";
type DiscoverData = Schemas["DiscoverOut"];
type Suggestion = Schemas["SuggestionOut"];

function clock(ms?: number | null): string {
  if (!ms) return "";
  const s = Math.floor(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function soundcloudEmbed(permalink: string): string {
  const params = new URLSearchParams({
    url: permalink,
    auto_play: "true",
    show_artwork: "true",
    visual: "false",
    show_comments: "false",
  });
  return `https://w.soundcloud.com/player/?${params}`;
}

/**
 * Discover: new music that fits the whole party, from open and indie catalogues.
 * Audius songs can join the party. SoundCloud songs play here, in SoundCloud's own
 * player, and never join the party mix (SoundCloud's terms forbid mixing services).
 */
export function DiscoverView() {
  const { code: raw } = useParams<{ code: string }>();
  const code = raw.toUpperCase();
  const [source, setSource] = useState<Source>("audius");
  const [data, setData] = useState<DiscoverData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [added, setAdded] = useState<Set<string>>(new Set());
  const [playing, setPlaying] = useState<string | null>(null);
  const [embed, setEmbed] = useState<string | null>(null);
  const audio = useRef<HTMLAudioElement | null>(null);

  async function load(src: Source, refresh = false) {
    setLoading(true);
    setError(null);
    const { data: d, error: err } = await api.GET("/parties/{code}/discover", {
      params: { path: { code }, query: { source: src, refresh } },
    });
    setLoading(false);
    setData(d ?? null);
    if (!d) setError(errorMessage(err));
  }

  useEffect(() => {
    let stale = false;
    void api
      .GET("/parties/{code}/discover", { params: { path: { code }, query: { source } } })
      .then(({ data: d, error: err }) => {
        if (stale) return;
        setLoading(false);
        setData(d ?? null);
        setError(d ? null : errorMessage(err));
      });
    return () => {
      stale = true;
    };
  }, [code, source]);

  useEffect(() => () => audio.current?.pause(), []);

  function switchTo(src: Source) {
    if (src === source) return;
    audio.current?.pause();
    setPlaying(null);
    setEmbed(null);
    setData(null);
    setLoading(true);
    setSource(src);
  }

  function preview(s: Suggestion) {
    if (!data?.audius_app_name) return;
    audio.current ??= new Audio();
    const a = audio.current;
    if (playing === s.id) {
      a.pause();
      setPlaying(null);
      return;
    }
    a.src = AudiusEngine.streamUrl(s.id, data.audius_app_name);
    a.onended = () => setPlaying(null);
    void a.play().catch(() => setPlaying(null));
    setPlaying(s.id);
  }

  async function add(s: Suggestion) {
    setError(null);
    const { error: err } = await api.POST("/parties/{code}/discover/add", {
      params: { path: { code } },
      body: { track_id: s.id },
    });
    if (err) return setError(errorMessage(err));
    setAdded((prev) => new Set(prev).add(s.id));
  }

  const tab = (src: Source, label: string) => (
    <button
      type="button"
      onClick={() => switchTo(src)}
      className={`rounded-full px-4 py-1.5 text-sm font-medium transition ${
        source === src ? "bg-foreground text-background" : "opacity-60 hover:opacity-100"
      }`}
    >
      {label}
    </button>
  );

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <Link href={`/party/${code}`} className="text-sm opacity-60 hover:opacity-100">
            ← Back to the party
          </Link>
          <h1 className="text-3xl font-semibold tracking-tight">Discover</h1>
          <p className="mt-1 text-sm opacity-70">New and independent music picked for everyone here.</p>
        </div>
        <div className="flex gap-1 rounded-full border border-black/10 p-1 dark:border-white/15">
          {tab("audius", "Audius")}
          {tab("soundcloud", "SoundCloud")}
        </div>
      </header>

      {data && (data.seed_artists.length > 0 || data.seed_tags.length > 0) && (
        <p className="text-sm opacity-70">
          Based on{" "}
          {[...data.seed_artists.slice(0, 3), ...data.seed_tags.slice(0, 3).map((t) => `#${t}`)].join(", ")}
          <Button variant="ghost" className="ml-2 px-2 py-1" onClick={() => load(source, true)} disabled={loading}>
            Refresh
          </Button>
        </p>
      )}
      {data?.note && <p className="rounded-lg bg-black/[.04] px-3 py-2 text-sm dark:bg-white/[.06]">{data.note}</p>}
      <ErrorNote message={error} />

      {embed && (
        <Card title="Playing on SoundCloud">
          <iframe
            title="SoundCloud player"
            className="w-full rounded-lg"
            height={166}
            allow="autoplay"
            src={soundcloudEmbed(embed)}
          />
          <p className="mt-2 text-xs opacity-60">
            Powered by{" "}
            <a href="https://soundcloud.com" target="_blank" rel="noreferrer" className="underline">
              SoundCloud
            </a>
            . Support artists by following them there.
          </p>
        </Card>
      )}

      {loading ? (
        <p className="py-12 text-center text-sm opacity-60">Finding music the whole group will like…</p>
      ) : data && data.suggestions.length === 0 && !data.note ? (
        <p className="py-12 text-center text-sm opacity-60">Nothing new yet. Add more music to the party first.</p>
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {data?.suggestions.map((s) => (
            <li
              key={`${s.provider}-${s.id}`}
              className="flex gap-3 rounded-2xl border border-black/10 p-3 dark:border-white/15"
            >
              {s.artwork_url ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={s.artwork_url} alt="" className="h-20 w-20 flex-none rounded-lg object-cover" />
              ) : (
                <div className="h-20 w-20 flex-none rounded-lg bg-black/[.06] dark:bg-white/[.08]" />
              )}
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium" title={s.title}>
                  {s.title}
                </p>
                <p className="truncate text-sm opacity-70">
                  <a href={s.permalink_url} target="_blank" rel="noreferrer" className="hover:underline">
                    {s.artists.join(", ") || "Unknown artist"}
                  </a>
                  {s.duration_ms ? <span className="opacity-60"> · {clock(s.duration_ms)}</span> : null}
                </p>
                <p className="mt-1 truncate text-xs opacity-60" title={s.reason}>
                  {s.reason}
                </p>
                <div className="mt-2 flex flex-wrap items-center gap-1.5">
                  {s.provider === "audius" ? (
                    <>
                      <Button className="px-3 py-1" onClick={() => preview(s)}>
                        {playing === s.id ? "Pause" : "Preview"}
                      </Button>
                      <Button
                        variant={added.has(s.id) ? "ghost" : "primary"}
                        className="px-3 py-1"
                        disabled={added.has(s.id)}
                        onClick={() => add(s)}
                      >
                        {added.has(s.id) ? "Added ✓" : "Add to party"}
                      </Button>
                    </>
                  ) : (
                    <>
                      <Button className="px-3 py-1" onClick={() => setEmbed(s.permalink_url)}>
                        Play
                      </Button>
                      <a
                        href={s.permalink_url}
                        target="_blank"
                        rel="noreferrer"
                        className="text-xs underline opacity-70"
                      >
                        Open on SoundCloud
                      </a>
                    </>
                  )}
                  {s.genre && <Badge>{s.genre}</Badge>}
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
