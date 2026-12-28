import { errorKind, type EngineErrorKind, type EngineEvent, type PlaybackEngine, type Provider, type QueueItem } from "./engine";

/**
 * Plays the party's master playlist across services.
 *
 * For each song it tries the service the blend picked, then any other service that
 * has the song (`alternates`). A song no connected service can play is skipped. If a
 * whole engine dies (Spotify lender lost Premium, token revoked) the host page can
 * hand back a replacement engine (the next lender); otherwise that service is turned
 * off for the rest of the party and its songs fall back to other services.
 */

export type PlayerStatus = "idle" | "loading" | "playing" | "paused" | "blocked" | "finished";

export interface PlayerState {
  queue: QueueItem[];
  current: QueueItem | null;
  /** Index of `current` in `queue`, or -1 (not started, or vetoed while playing). */
  index: number;
  status: PlayerStatus;
  provider: Provider | null;
  positionMs: number;
  durationMs: number;
  /** entry_id → why it was skipped. */
  skipped: Record<string, string>;
  /** Services that stopped working this session. */
  disabled: Provider[];
  message: string | null;
}

export interface NowPlayingReport {
  entryId: string;
  status: "playing" | "paused" | "stopped";
  provider: Provider | null;
  positionMs: number;
}

export interface ControllerOptions {
  engines: Partial<Record<Provider, PlaybackEngine>>;
  onState?: (state: PlayerState) => void;
  onReport?: (report: NowPlayingReport) => void;
  /** An engine can't work any more. Return a ready replacement, or null to turn it off. */
  onEngineFailed?: (provider: Provider, kind: EngineErrorKind, message: string) => Promise<PlaybackEngine | null>;
  /** Fade-out length for manual skips; 0 disables. */
  fadeMs?: number;
  sleep?: (ms: number) => Promise<void>;
}

/** Fallback order after the blend's own pick. */
const PROVIDER_ORDER: Provider[] = ["spotify", "youtube", "audius"];
const FADE_STEPS = 6;
const RESTART_THRESHOLD_MS = 3000;
const MAX_REPLACEMENTS = 5;

interface Candidate {
  provider: Provider;
  id: string;
}

export class QueueController {
  private engines: Partial<Record<Provider, PlaybackEngine>>;
  private unsubs = new Map<Provider, () => void>();
  private disabled = new Set<Provider>();
  private replacements = 0;
  private gen = 0;
  private volume = 1;
  private readonly fadeMs: number;
  private readonly sleep: (ms: number) => Promise<void>;
  private state: PlayerState = {
    queue: [],
    current: null,
    index: -1,
    status: "idle",
    provider: null,
    positionMs: 0,
    durationMs: 0,
    skipped: {},
    disabled: [],
    message: null,
  };

  constructor(private readonly opts: ControllerOptions) {
    this.engines = { ...opts.engines };
    this.fadeMs = opts.fadeMs ?? 600;
    this.sleep = opts.sleep ?? ((ms) => new Promise((r) => setTimeout(r, ms)));
    for (const [p, e] of Object.entries(this.engines) as [Provider, PlaybackEngine][]) this.watch(p, e);
  }

  getState(): PlayerState {
    return this.state;
  }

  // ---- public controls -------------------------------------------------------

  /** Replace the queue (after a reorder/veto) without interrupting the current song. */
  updateQueue(queue: QueueItem[]): void {
    const cur = this.state.current;
    const index = cur ? queue.findIndex((q) => q.entry_id === cur.entry_id) : -1;
    this.set({ queue, index, current: index >= 0 ? queue[index] : cur });
  }

  /** Call synchronously inside a click handler (browser autoplay rules). */
  unlock(): void {
    for (const e of Object.values(this.engines)) e?.unlock?.();
  }

  async start(fromIndex = 0): Promise<void> {
    this.state.skipped = {};
    await this.playFrom(fromIndex, { fade: false });
  }

  async next(): Promise<void> {
    await this.playFrom(this.nextIndex(), { fade: true });
  }

  async prev(): Promise<void> {
    const engine = this.activeEngine();
    if (engine && this.state.positionMs > RESTART_THRESHOLD_MS && this.state.status !== "loading") {
      await engine.seek(0);
      this.set({ positionMs: 0 });
      return;
    }
    const i = this.state.index > 0 ? this.state.index - 1 : 0;
    await this.playFrom(i, { fade: true });
  }

  async jump(entryId: string): Promise<void> {
    const i = this.state.queue.findIndex((q) => q.entry_id === entryId);
    if (i >= 0) await this.playFrom(i, { fade: true });
  }

  async togglePause(): Promise<void> {
    const { status } = this.state;
    if (status === "playing") return this.pause();
    if (status === "paused") return this.resume();
    if (status === "blocked") return this.playFrom(Math.max(this.state.index, 0), { fade: false });
    if (status === "idle" || status === "finished") return this.start();
  }

  async pause(): Promise<void> {
    const engine = this.activeEngine();
    if (!engine || this.state.status !== "playing") return;
    await engine.pause();
    this.set({ status: "paused" });
    this.report("paused");
  }

  async resume(): Promise<void> {
    const engine = this.activeEngine();
    if (!engine || this.state.status !== "paused") return;
    await engine.resume();
    this.set({ status: "playing" });
    this.report("playing");
  }

  async seek(positionMs: number): Promise<void> {
    await this.activeEngine()?.seek(positionMs);
    this.set({ positionMs });
  }

  async setVolume(volume: number): Promise<void> {
    this.volume = Math.max(0, Math.min(1, volume));
    await this.activeEngine()?.setVolume(this.volume);
  }

  async stop(): Promise<void> {
    this.gen++;
    await this.activeEngine()?.stop();
    if (this.state.current) this.report("stopped");
    this.set({ status: "idle", provider: null });
  }

  async destroy(): Promise<void> {
    await this.stop().catch(() => undefined);
    for (const u of this.unsubs.values()) u();
    this.unsubs.clear();
    // The controller owns its engines (including replacements it was handed).
    await Promise.all(Object.values(this.engines).map((e) => e?.destroy().catch(() => undefined)));
    this.engines = {};
  }

  // ---- core -----------------------------------------------------------------

  /** Services that can play this song right now, best first. */
  candidates(item: QueueItem): Candidate[] {
    const out: Candidate[] = [];
    const seen = new Set<string>();
    const add = (p: string | null | undefined, id: string | null | undefined) => {
      if (!p || !id || seen.has(p)) return;
      seen.add(p);
      const provider = p as Provider;
      if (this.engines[provider] && !this.disabled.has(provider)) out.push({ provider, id });
    };
    if (item.provider) add(item.provider, item.provider_track_id ?? item.alternates[item.provider]);
    for (const p of PROVIDER_ORDER) add(p, item.alternates[p]);
    return out;
  }

  private nextIndex(): number {
    const { index, current, queue } = this.state;
    if (index >= 0) return index + 1;
    if (!current) return 0;
    // The current song was vetoed while playing: carry on from where it used to be.
    const after = queue.findIndex((q) => q.position > current.position);
    return after < 0 ? queue.length : after;
  }

  private async playFrom(start: number, { fade }: { fade: boolean }): Promise<void> {
    const gen = ++this.gen;
    if (fade) await this.fadeOut(gen);
    if (gen !== this.gen) return;

    const { queue } = this.state;
    for (let i = Math.max(0, start); i < queue.length; i++) {
      const item = queue[i];
      this.set({ index: i, current: item, status: "loading", positionMs: 0, durationMs: item.duration_ms ?? 0, message: null });
      const outcome = await this.playItem(item, gen);
      if (gen !== this.gen || outcome !== "skipped") return;
    }
    await this.activeEngine()?.stop();
    this.set({ status: "finished", provider: null, message: null });
    if (this.state.current) this.report("stopped");
  }

  private async playItem(item: QueueItem, gen: number): Promise<"playing" | "blocked" | "skipped" | "cancelled"> {
    const tried = new Set<Provider>();
    let lastMessage = "No connected service has this song";
    for (;;) {
      const cand = this.candidates(item).find((c) => !tried.has(c.provider));
      if (!cand) {
        this.set({ skipped: { ...this.state.skipped, [item.entry_id]: lastMessage } });
        return "skipped";
      }
      tried.add(cand.provider);
      const engine = this.engines[cand.provider];
      if (!engine) continue;
      try {
        await this.handoff(cand.provider);
        await engine.play(cand.id);
        if (gen !== this.gen) {
          // Someone skipped while this was loading; don't let it play over the new song.
          if (this.state.provider !== cand.provider) void engine.stop().catch(() => undefined);
          return "cancelled";
        }
        this.set({ status: "playing", provider: cand.provider, message: null });
        this.report("playing");
        return "playing";
      } catch (e) {
        if (gen !== this.gen) return "cancelled";
        const kind = errorKind(e);
        const message = e instanceof Error ? e.message : String(e);
        if (kind === "autoplay") {
          this.set({ status: "blocked", provider: cand.provider, message: "Tap play to start the music" });
          return "blocked";
        }
        if (kind === "account_error" || kind === "auth_error") {
          const replaced = await this.failEngine(cand.provider, kind, message);
          if (gen !== this.gen) return "cancelled";
          if (replaced) tried.delete(cand.provider);
        }
        lastMessage = message;
      }
    }
  }

  /** Make `provider` the active engine, silencing whichever played before. */
  private async handoff(provider: Provider): Promise<void> {
    const prev = this.state.provider;
    if (prev && prev !== provider) await this.engines[prev]?.stop().catch(() => undefined);
    this.set({ provider });
    await this.engines[provider]?.setVolume(this.volume).catch(() => undefined);
  }

  private async fadeOut(gen: number): Promise<void> {
    const engine = this.activeEngine();
    if (!engine || this.state.status !== "playing") return;
    if (this.fadeMs > 0) {
      for (let s = FADE_STEPS - 1; s >= 0; s--) {
        if (gen !== this.gen) return;
        await engine.setVolume((this.volume * s) / FADE_STEPS).catch(() => undefined);
        await this.sleep(this.fadeMs / FADE_STEPS);
      }
    }
    await engine.stop().catch(() => undefined);
    await engine.setVolume(this.volume).catch(() => undefined);
  }

  private async failEngine(provider: Provider, kind: EngineErrorKind, message: string): Promise<boolean> {
    const old = this.engines[provider];
    this.unsubs.get(provider)?.();
    this.unsubs.delete(provider);
    delete this.engines[provider];
    void old?.destroy().catch(() => undefined);

    let replacement: PlaybackEngine | null = null;
    if (this.opts.onEngineFailed && this.replacements < MAX_REPLACEMENTS) {
      this.replacements++;
      replacement = await this.opts.onEngineFailed(provider, kind, message).catch(() => null);
    }
    if (replacement) {
      this.engines[provider] = replacement;
      this.watch(provider, replacement);
      return true;
    }
    this.disabled.add(provider);
    this.set({ disabled: [...this.disabled], message });
    return false;
  }

  private watch(provider: Provider, engine: PlaybackEngine): void {
    this.unsubs.set(
      provider,
      engine.subscribe((e) => this.onEngineEvent(provider, engine, e)),
    );
  }

  private onEngineEvent(provider: Provider, engine: PlaybackEngine, e: EngineEvent): void {
    // Only the engine that's actually playing the current song may move the queue.
    if (this.engines[provider] !== engine || this.state.provider !== provider) return;
    const { status } = this.state;
    if (status !== "playing" && status !== "paused") return;

    if (e.type === "progress") {
      const synced: PlayerStatus = e.paused ? "paused" : "playing";
      this.set({ positionMs: e.positionMs, durationMs: e.durationMs || this.state.durationMs, status: synced });
      if (synced !== status) this.report(synced);
      return;
    }
    if (e.type === "ended") {
      void this.playFrom(this.nextIndex(), { fade: false });
      return;
    }
    // error
    if (e.kind === "autoplay") {
      this.set({ status: "blocked", message: "Tap play to start the music" });
    } else if (e.kind === "account_error" || e.kind === "auth_error") {
      const gen = ++this.gen;
      void this.failEngine(provider, e.kind, e.message).then(() => {
        if (gen === this.gen) void this.playFrom(Math.max(this.state.index, 0), { fade: false });
      });
    } else {
      // Song died mid-play: skip ahead rather than retry the same broken source.
      this.set({ skipped: { ...this.state.skipped, [this.state.current?.entry_id ?? ""]: e.message } });
      void this.playFrom(this.nextIndex(), { fade: false });
    }
  }

  private activeEngine(): PlaybackEngine | undefined {
    return this.state.provider ? this.engines[this.state.provider] : undefined;
  }

  private report(status: NowPlayingReport["status"]): void {
    const cur = this.state.current;
    if (!cur) return;
    this.opts.onReport?.({ entryId: cur.entry_id, status, provider: this.state.provider, positionMs: this.state.positionMs });
  }

  private set(patch: Partial<PlayerState>): void {
    this.state = { ...this.state, ...patch };
    this.opts.onState?.(this.state);
  }
}
