import { describe, expect, it, vi } from "vitest";

import { QueueController, type NowPlayingReport } from "./controller";
import { EngineError, Emitter, type EngineEvent, type PlaybackEngine, type Provider, type QueueItem } from "./engine";

class FakeEngine implements PlaybackEngine {
  events = new Emitter();
  played: string[] = [];
  stops = 0;
  destroyed = false;
  volume = 1;
  /** track id → error play() should throw */
  failures = new Map<string, EngineError>();

  constructor(readonly provider: Provider) {}

  init = async () => {};
  async play(id: string) {
    const err = this.failures.get(id);
    if (err) throw err;
    this.played.push(id);
  }
  pause = async () => {};
  resume = async () => {};
  seek = vi.fn(async () => {});
  async setVolume(v: number) {
    this.volume = v;
  }
  async stop() {
    this.stops++;
  }
  subscribe(l: (e: EngineEvent) => void) {
    return this.events.subscribe(l);
  }
  async destroy() {
    this.destroyed = true;
  }
  emit(e: EngineEvent) {
    this.events.emit(e);
  }
}

function item(n: number, alternates: Record<string, string>, provider?: Provider): QueueItem {
  const p = provider ?? (Object.keys(alternates)[0] as Provider);
  return {
    entry_id: `e${n}`,
    position: n,
    title: `Song ${n}`,
    artists: ["Artist"],
    duration_ms: 180_000,
    provider: p,
    provider_track_id: alternates[p],
    lender_member_id: null,
    alternates,
  };
}

const flush = () => new Promise((r) => setTimeout(r, 0));

function setup(queue: QueueItem[], extra: Partial<ConstructorParameters<typeof QueueController>[0]> = {}) {
  const spotify = new FakeEngine("spotify");
  const youtube = new FakeEngine("youtube");
  const reports: NowPlayingReport[] = [];
  const c = new QueueController({
    engines: { spotify, youtube },
    onReport: (r) => reports.push(r),
    fadeMs: 0,
    ...extra,
  });
  c.updateQueue(queue);
  return { c, spotify, youtube, reports };
}

describe("QueueController", () => {
  it("hands off between services track by track", async () => {
    const { c, spotify, youtube, reports } = setup([
      item(0, { spotify: "s0" }),
      item(1, { youtube: "y1" }),
      item(2, { spotify: "s2" }),
    ]);
    await c.start();
    expect(spotify.played).toEqual(["s0"]);
    expect(c.getState()).toMatchObject({ status: "playing", provider: "spotify", index: 0 });

    spotify.emit({ type: "ended" });
    await flush();
    expect(youtube.played).toEqual(["y1"]);
    expect(spotify.stops).toBe(1); // silenced on handoff
    expect(c.getState().provider).toBe("youtube");

    youtube.emit({ type: "ended" });
    await flush();
    expect(spotify.played).toEqual(["s0", "s2"]);

    spotify.emit({ type: "ended" });
    await flush();
    expect(c.getState().status).toBe("finished");
    expect(reports.map((r) => `${r.entryId}:${r.status}`)).toEqual([
      "e0:playing",
      "e1:playing",
      "e2:playing",
      "e2:stopped",
    ]);
  });

  it("falls back to another service when the chosen one can't play", async () => {
    const { c, spotify, youtube } = setup([item(0, { spotify: "s0", youtube: "y0" })]);
    spotify.failures.set("s0", new EngineError("unplayable", "region"));
    await c.start();
    expect(youtube.played).toEqual(["y0"]);
    expect(c.getState().provider).toBe("youtube");
  });

  it("skips songs nobody can play and doesn't loop forever", async () => {
    const { c, youtube } = setup([
      item(0, { youtube: "bad0" }),
      item(1, { youtube: "bad1" }),
      item(2, { youtube: "ok" }),
    ]);
    youtube.failures.set("bad0", new EngineError("unplayable", "embedding off"));
    youtube.failures.set("bad1", new EngineError("unplayable", "removed"));
    await c.start();
    expect(youtube.played).toEqual(["ok"]);
    expect(Object.keys(c.getState().skipped)).toEqual(["e0", "e1"]);

    youtube.failures.set("ok", new EngineError("unplayable", "x"));
    await c.start();
    expect(c.getState().status).toBe("finished");
  });

  it("falls back to Audius, which needs no account", async () => {
    const spotify = new FakeEngine("spotify");
    const audius = new FakeEngine("audius");
    const c = new QueueController({ engines: { spotify, audius }, fadeMs: 0, onEngineFailed: async () => null });
    c.updateQueue([item(0, { spotify: "s0", audius: "a0" })]);
    spotify.failures.set("s0", new EngineError("account_error", "no premium"));
    await c.start();
    expect(audius.played).toEqual(["a0"]);
    expect(c.getState()).toMatchObject({ provider: "audius", status: "playing", disabled: ["spotify"] });
  });

  it("skips songs on services that aren't connected", async () => {
    const youtube = new FakeEngine("youtube");
    const c = new QueueController({ engines: { youtube }, fadeMs: 0 });
    c.updateQueue([item(0, { spotify: "s0" }), item(1, { spotify: "s1", youtube: "y1" })]);
    await c.start();
    expect(youtube.played).toEqual(["y1"]);
    expect(c.getState().skipped.e0).toMatch(/No connected service/);
  });

  it("swaps in the next lender when a Spotify account fails", async () => {
    const backup = new FakeEngine("spotify");
    const onEngineFailed = vi.fn(async () => backup);
    const { c, spotify } = setup([item(0, { spotify: "s0" })], { onEngineFailed });
    spotify.failures.set("s0", new EngineError("account_error", "no premium"));
    await c.start();
    expect(onEngineFailed).toHaveBeenCalledWith("spotify", "account_error", "no premium");
    expect(spotify.destroyed).toBe(true);
    expect(backup.played).toEqual(["s0"]);
    // Events from the dead engine are ignored; the backup drives the queue.
    spotify.emit({ type: "ended" });
    await flush();
    expect(c.getState().status).toBe("playing");
  });

  it("turns a service off when no replacement exists", async () => {
    const { c, spotify, youtube } = setup([item(0, { spotify: "s0", youtube: "y0" }), item(1, { spotify: "s1" })], {
      onEngineFailed: async () => null,
    });
    spotify.failures.set("s0", new EngineError("auth_error", "revoked"));
    await c.start();
    expect(youtube.played).toEqual(["y0"]);
    expect(c.getState().disabled).toEqual(["spotify"]);
    youtube.emit({ type: "ended" });
    await flush();
    expect(c.getState().skipped.e1).toBeDefined();
    expect(c.getState().status).toBe("finished");
  });

  it("waits for a tap when the browser blocks autoplay", async () => {
    const { c, youtube } = setup([item(0, { youtube: "y0" })]);
    youtube.failures.set("y0", new EngineError("autoplay", "blocked"));
    await c.start();
    expect(c.getState().status).toBe("blocked");
    youtube.failures.clear();
    await c.togglePause();
    expect(youtube.played).toEqual(["y0"]);
    expect(c.getState().status).toBe("playing");
  });

  it("keeps the current song when the queue is edited", async () => {
    const a = item(0, { spotify: "s0" });
    const b = item(1, { spotify: "s1" });
    const d = item(2, { spotify: "s2" });
    const { c, spotify } = setup([a, b, d]);
    await c.start();
    c.updateQueue([d, a, b]); // moved
    expect(c.getState().index).toBe(1);
    c.updateQueue([b, d]); // current vetoed
    expect(c.getState().current?.entry_id).toBe("e0");
    spotify.emit({ type: "ended" });
    await flush();
    expect(spotify.played.at(-1)).toBe("s1");
  });

  it("supports skip, jump and prev-restarts", async () => {
    const { c, spotify, youtube } = setup([item(0, { spotify: "s0" }), item(1, { youtube: "y1" }), item(2, { spotify: "s2" })]);
    await c.start();
    await c.next();
    expect(youtube.played).toEqual(["y1"]);
    await c.jump("e2");
    expect(spotify.played).toEqual(["s0", "s2"]);
    spotify.emit({ type: "progress", positionMs: 10_000, durationMs: 180_000, paused: false });
    await c.prev();
    expect(spotify.seek).toHaveBeenCalledWith(0);
    await c.prev();
    expect(youtube.played).toEqual(["y1", "y1"]);
  });

  it("fades out on manual skip and restores volume", async () => {
    const sleep = vi.fn(async () => {});
    const { c, spotify } = setup([item(0, { spotify: "s0" }), item(1, { spotify: "s1" })], { fadeMs: 600, sleep });
    await c.start();
    const volumes: number[] = [];
    const orig = spotify.setVolume.bind(spotify);
    spotify.setVolume = async (v) => {
      volumes.push(v);
      await orig(v);
    };
    await c.next();
    expect(sleep).toHaveBeenCalled();
    expect(volumes).toContain(0);
    expect(spotify.volume).toBe(1);
    expect(spotify.played).toEqual(["s0", "s1"]);
  });

  it("follows pauses made outside the app and reports them", async () => {
    const { c, spotify, reports } = setup([item(0, { spotify: "s0" })]);
    await c.start();
    spotify.emit({ type: "progress", positionMs: 5000, durationMs: 180_000, paused: true });
    expect(c.getState()).toMatchObject({ status: "paused", positionMs: 5000 });
    expect(reports.at(-1)?.status).toBe("paused");
  });
});
