"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { useParty } from "@/components/party/useParty";
import { Badge, Button, Card, ErrorNote, providerTone } from "@/components/ui";
import { api, errorMessage, PROVIDER_LABEL, type Schemas } from "@/lib/api/client";
import { QueueController, type NowPlayingReport, type PlayerState } from "@/player/controller";
import { EngineError, type EngineErrorKind, type PlaybackEngine, type Provider } from "@/player/engine";
import { SpotifyEngine } from "@/player/spotifyEngine";
import { AudiusEngine } from "@/player/audiusEngine";
import { YouTubeEngine } from "@/player/youtubeEngine";

type PlayerData = Schemas["PlayerOut"];
type EngineStatus = { state: "connecting" | "ready" | "off"; note: string };

/** Changes only when the host edits the playlist, not on every lobby ping. */
function blendKey(blend: Schemas["PartyOut"]["blend"] | undefined): string {
  if (!blend) return "none";
  return blend.entries.map((e) => `${e.id}:${e.position}:${e.vetoed ? 1 : 0}`).join(",");
}

function clock(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/**
 * The host's Party Player: runs on the device plugged into the speakers and plays the
 * master playlist through Spotify (a lender's Premium account) and YouTube, song by song.
 */
export function PlayerView() {
  const { code: raw } = useParams<{ code: string }>();
  const code = raw.toUpperCase();
  const { party, connected } = useParty(code);

  const [data, setData] = useState<PlayerData | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [player, setPlayer] = useState<PlayerState | null>(null);
  const [engines, setEngines] = useState<Partial<Record<Provider, EngineStatus>>>({});
  const [ready, setReady] = useState(false);

  const dataRef = useRef<PlayerData | null>(null);
  const ctrlRef = useRef<QueueController | null>(null);
  const ytBox = useRef<HTMLDivElement>(null);

  const key = blendKey(party?.blend);

  // Load (and reload after edits) the queue.
  useEffect(() => {
    let stale = false;
    void api.GET("/parties/{code}/player", { params: { path: { code } } }).then(({ data: d, error }) => {
      if (stale) return;
      if (!d) {
        setLoadError(errorMessage(error));
        return;
      }
      dataRef.current = d;
      setData(d);
      setLoadError(null);
      ctrlRef.current?.updateQueue(d.queue);
    });
    return () => {
      stale = true;
    };
  }, [code, key]);

  const hasData = data !== null;

  // Build the engines once, when the first queue arrives.
  useEffect(() => {
    const first = dataRef.current;
    if (!hasData || !first) return;
    let cancelled = false;
    let ctrl: QueueController | null = null;
    const created: PlaybackEngine[] = [];
    const note = (p: Provider, s: EngineStatus) => setEngines((prev) => ({ ...prev, [p]: s }));

    const tokens = new Map<string, { token: string; until: number }>();
    const tokenFor = (memberId: string) => async () => {
      const hit = tokens.get(memberId);
      if (hit && hit.until - 60_000 > Date.now()) return hit.token;
      const { data: t, error } = await api.POST("/parties/{code}/player/token", {
        params: { path: { code } },
        body: { member_id: memberId },
      });
      if (!t) throw new EngineError("auth_error", errorMessage(error));
      tokens.set(memberId, { token: t.access_token, until: Date.parse(t.expires_at) });
      return t.access_token;
    };

    const reportIssue = (memberId: string, kind: EngineErrorKind) => {
      if (kind !== "account_error" && kind !== "auth_error") return;
      void api.POST("/parties/{code}/player/issue", {
        params: { path: { code } },
        body: { member_id: memberId, provider: "spotify", kind },
      });
    };

    // Try each Spotify lender in turn (Premium first) until one can play here.
    let lenderIdx = 0;
    const nextSpotify = async (): Promise<PlaybackEngine | null> => {
      const lenders = dataRef.current?.spotify_lenders ?? [];
      while (lenderIdx < lenders.length && !cancelled) {
        const lender = lenders[lenderIdx];
        note("spotify", { state: "connecting", note: `Connecting ${lender.display_name}'s Spotify…` });
        const engine = new SpotifyEngine(tokenFor(lender.member_id), `Vibe Tribe · ${first.party_name}`);
        try {
          await engine.init();
          if (cancelled) {
            void engine.destroy();
            return null;
          }
          created.push(engine);
          note("spotify", { state: "ready", note: `Playing through ${lender.display_name}'s account` });
          return engine;
        } catch (e) {
          void engine.destroy();
          const kind = e instanceof EngineError ? e.kind : "unknown";
          const message = e instanceof Error ? e.message : String(e);
          if (kind !== "account_error" && kind !== "auth_error") {
            // A browser problem (no DRM support, script blocked): other lenders won't help.
            note("spotify", { state: "off", note: message });
            return null;
          }
          reportIssue(lender.member_id, kind);
          lenderIdx++;
        }
      }
      note("spotify", {
        state: "off",
        note: lenders.length ? "No lent Spotify account could play here" : "Nobody lent Spotify Premium",
      });
      return null;
    };

    const onEngineFailed = async (provider: Provider, kind: EngineErrorKind, message: string) => {
      if (provider !== "spotify") {
        note(provider, { state: "off", note: message });
        return null;
      }
      const lender = dataRef.current?.spotify_lenders[lenderIdx];
      if (lender) reportIssue(lender.member_id, kind);
      lenderIdx++;
      return nextSpotify();
    };

    const onReport = (r: NowPlayingReport) => {
      void api.PUT("/parties/{code}/player/now-playing", {
        params: { path: { code } },
        body: { entry_id: r.entryId, status: r.status, provider: r.provider, position_ms: r.positionMs },
      });
    };

    void (async () => {
      const ready: Partial<Record<Provider, PlaybackEngine>> = {};
      const wantsYouTube = first.youtube_available || first.queue.some((q) => q.alternates.youtube);
      const tasks: Promise<void>[] = [];
      if (wantsYouTube && ytBox.current) {
        const yt = new YouTubeEngine(ytBox.current);
        created.push(yt);
        note("youtube", { state: "connecting", note: "Loading the YouTube player…" });
        tasks.push(
          yt.init().then(
            () => {
              ready.youtube = yt;
              note("youtube", { state: "ready", note: "Plays in this browser" });
            },
            (e: unknown) => note("youtube", { state: "off", note: e instanceof Error ? e.message : String(e) }),
          ),
        );
      } else {
        note("youtube", { state: "off", note: "No YouTube songs in this playlist" });
      }
      tasks.push(
        nextSpotify().then((e) => {
          if (e) ready.spotify = e;
        }),
      );
      if (first.audius_app_name && first.queue.some((q) => q.alternates.audius)) {
        const au = new AudiusEngine(first.audius_app_name);
        created.push(au);
        tasks.push(
          au.init().then(() => {
            ready.audius = au;
            note("audius", { state: "ready", note: "Free for everyone, no account needed" });
          }),
        );
      } else {
        note("audius", { state: "off", note: "No Audius songs in this playlist" });
      }
      await Promise.all(tasks);
      if (cancelled) return;
      ctrl = new QueueController({ engines: ready, onState: setPlayer, onReport, onEngineFailed });
      ctrl.updateQueue(dataRef.current?.queue ?? first.queue);
      ctrlRef.current = ctrl;
      setReady(true);
    })();

    return () => {
      cancelled = true;
      ctrlRef.current = null;
      if (ctrl) void ctrl.destroy();
      else for (const e of created) void e.destroy();
    };
  }, [hasData, code]);

  const start = useCallback(() => {
    const ctrl = ctrlRef.current;
    if (!ctrl) return;
    // Inside the click, so the browser lets the players make sound later without another tap.
    ctrl.unlock();
    const np = data?.now_playing;
    const resumeAt = np?.entry_id && np.status !== "stopped" ? ctrl.getState().queue.findIndex((q) => q.entry_id === np.entry_id) : -1;
    void ctrl.start(Math.max(resumeAt, 0));
  }, [data]);

  if (loadError && !data) {
    return (
      <div className="mx-auto max-w-md py-16 text-center">
        <p className="text-lg font-medium">{loadError}</p>
        <Link href={`/party/${code}`} className="mt-4 inline-block text-sm underline">
          Back to the party
        </Link>
      </div>
    );
  }
  if (!data) return <p className="py-16 text-center text-sm opacity-60">Loading player…</p>;

  const queue = player?.queue ?? data.queue;
  const current = player?.current ?? null;
  const status = player?.status ?? "idle";
  const started = status !== "idle";
  const duration = player?.durationMs || current?.duration_ms || 0;
  const wantsYouTube = data.youtube_available || data.queue.some((q) => q.alternates.youtube);
  const lenderName = (id: string | null | undefined) => party?.members.find((m) => m.id === id)?.display_name;

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <Link href={`/party/${code}`} className="text-sm opacity-60 hover:opacity-100">
            ← {data.party_name}
          </Link>
          <h1 className="text-3xl font-semibold tracking-tight">Party Player</h1>
        </div>
        <span className="text-xs opacity-60">
          {connected ? `${party?.listeners ?? 0} in the lobby` : "Reconnecting…"}
        </span>
      </header>

      {queue.length === 0 ? (
        <Card>
          <p className="text-sm opacity-70">
            There&apos;s nothing to play yet. Generate the blend in the{" "}
            <Link href={`/party/${code}`} className="underline">
              lobby
            </Link>{" "}
            first.
          </p>
        </Card>
      ) : (
        <div className="grid gap-6 lg:grid-cols-[1fr_380px]">
          <div className="space-y-6">
            <Card title="Now playing">
              {!started ? (
                <div className="flex flex-col items-start gap-3">
                  <p className="text-sm opacity-70">
                    {queue.length} songs ready. Keep this tab open on the device connected to the speakers.
                  </p>
                  <Button variant="primary" onClick={start} disabled={!ready}>
                    {ready
                      ? data.now_playing?.entry_id && data.now_playing.status !== "stopped"
                        ? "Resume the party"
                        : "Start the party"
                      : "Connecting players…"}
                  </Button>
                </div>
              ) : (
                <div className="space-y-4">
                  {current && (
                    <div>
                      <p className="text-2xl font-semibold leading-tight">{current.title}</p>
                      <p className="opacity-70">{current.artists.join(", ")}</p>
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {player?.provider && (
                          <Badge tone={providerTone(player.provider)}>via {PROVIDER_LABEL[player.provider]}</Badge>
                        )}
                        {status === "loading" && <Badge>loading…</Badge>}
                        {status === "finished" && <Badge tone="accent">that&apos;s the whole playlist</Badge>}
                      </div>
                    </div>
                  )}
                  <div className="space-y-1">
                    <input
                      type="range"
                      aria-label="Seek"
                      className="w-full accent-current"
                      min={0}
                      max={Math.max(duration, 1)}
                      value={Math.min(player?.positionMs ?? 0, duration)}
                      disabled={status !== "playing" && status !== "paused"}
                      onChange={(e) => void ctrlRef.current?.seek(Number(e.target.value))}
                    />
                    <div className="flex justify-between text-xs tabular-nums opacity-60">
                      <span>{clock(player?.positionMs ?? 0)}</span>
                      <span>{clock(duration)}</span>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Button onClick={() => void ctrlRef.current?.prev()} aria-label="Previous">
                      ⏮
                    </Button>
                    <Button variant="primary" onClick={() => void ctrlRef.current?.togglePause()}>
                      {status === "playing" || status === "loading" ? "Pause" : status === "finished" ? "Play again" : "Play"}
                    </Button>
                    <Button onClick={() => void ctrlRef.current?.next()} aria-label="Next">
                      ⏭
                    </Button>
                    <label className="ml-auto flex items-center gap-2 text-xs opacity-70">
                      Volume
                      <input
                        type="range"
                        min={0}
                        max={1}
                        step={0.05}
                        defaultValue={1}
                        onChange={(e) => void ctrlRef.current?.setVolume(Number(e.target.value))}
                      />
                    </label>
                  </div>
                  {player?.message && <ErrorNote message={player.message} />}
                </div>
              )}
            </Card>

            <Card title={`Up next (${queue.length})`}>
              <ol className="divide-y divide-black/5 dark:divide-white/10">
                {queue.map((q, i) => {
                  const isCurrent = current?.entry_id === q.entry_id;
                  const skipped = player?.skipped[q.entry_id];
                  return (
                    <li key={q.entry_id}>
                      <button
                        type="button"
                        disabled={!started}
                        onClick={() => void ctrlRef.current?.jump(q.entry_id)}
                        className={`flex w-full items-center gap-3 py-2 text-left text-sm disabled:cursor-default ${
                          isCurrent ? "font-semibold" : ""
                        } ${skipped ? "opacity-40" : ""}`}
                      >
                        <span className="w-6 text-right tabular-nums opacity-50">{isCurrent ? "▶" : i + 1}</span>
                        <span className="min-w-0 flex-1 truncate">
                          {q.title} <span className="font-normal opacity-60">· {q.artists.join(", ")}</span>
                        </span>
                        {skipped ? (
                          <span className="text-xs" title={skipped}>
                            skipped
                          </span>
                        ) : (
                          q.provider && <Badge tone={providerTone(q.provider)}>{PROVIDER_LABEL[q.provider]}</Badge>
                        )}
                      </button>
                    </li>
                  );
                })}
              </ol>
            </Card>
          </div>

          <div className="space-y-6">
{wantsYouTube && (
            <Card title="Video">
              {/* YouTube requires its player to stay visible (at least 200x200) while it plays. */}
              <div
                ref={ytBox}
                className="aspect-video w-full overflow-hidden rounded-lg bg-black/[.06] dark:bg-white/[.06]"
              />
              {player?.provider !== "youtube" && (
                <p className="mt-2 text-xs opacity-50">YouTube songs show here while they play.</p>
              )}
            </Card>
            )}
            <Card title="Services">
              <ul className="space-y-3 text-sm">
                {(["spotify", "youtube", "audius"] as const).map((p) => {
                  const s = engines[p];
                  const down = player?.disabled.includes(p);
                  const state = down ? "off" : (s?.state ?? "connecting");
                  return (
                    <li key={p}>
                      <div className="flex items-center gap-2">
                        <Badge tone={providerTone(p)}>{PROVIDER_LABEL[p]}</Badge>
                        <span className="text-xs opacity-70">
                          {state === "ready" ? "ready" : state === "connecting" ? "connecting…" : "off"}
                        </span>
                      </div>
                      {s?.note && <p className="mt-1 text-xs opacity-60">{s.note}</p>}
                    </li>
                  );
                })}
              </ul>
              {data.spotify_lenders.length > 0 && (
                <p className="mt-4 text-xs opacity-50">
                  Spotify lenders: {data.spotify_lenders.map((l) => l.display_name + (l.premium ? " (Premium)" : "")).join(", ")}
                </p>
              )}
              {current?.lender_member_id && player?.provider === "spotify" && lenderName(current.lender_member_id) && (
                <p className="mt-1 text-xs opacity-50">Picked for {lenderName(current.lender_member_id)}&apos;s account</p>
              )}
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}
