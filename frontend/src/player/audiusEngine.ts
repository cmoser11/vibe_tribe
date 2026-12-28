import { Emitter, EngineError, type EngineEvent, type PlaybackEngine } from "./engine";

const API = "https://api.audius.co/v1";
const START_TIMEOUT_MS = 15_000;

/**
 * Plays Audius tracks with a plain <audio> element: Audius streams are open MP3s,
 * so no account, SDK or token is needed, and they're ad-free for everyone.
 */
export class AudiusEngine implements PlaybackEngine {
  readonly provider = "audius" as const;
  private audio: HTMLAudioElement | null = null;
  private events = new Emitter();
  private active = false;
  private detach: (() => void) | null = null;

  constructor(private readonly appName: string) {}

  static streamUrl(trackId: string, appName: string): string {
    return `${API}/tracks/${encodeURIComponent(trackId)}/stream?app_name=${encodeURIComponent(appName)}`;
  }

  subscribe(listener: (e: EngineEvent) => void) {
    return this.events.subscribe(listener);
  }

  async init(): Promise<void> {
    const audio = new Audio();
    audio.preload = "auto";
    const progress = () =>
      this.active &&
      this.events.emit({
        type: "progress",
        positionMs: Math.round(audio.currentTime * 1000),
        durationMs: Number.isFinite(audio.duration) ? Math.round(audio.duration * 1000) : 0,
        paused: audio.paused,
      });
    const ended = () => this.active && this.events.emit({ type: "ended" });
    const failed = () =>
      this.active && this.events.emit({ type: "error", kind: "unplayable", message: "Audius stream failed" });
    audio.addEventListener("timeupdate", progress);
    audio.addEventListener("pause", progress);
    audio.addEventListener("ended", ended);
    audio.addEventListener("error", failed);
    this.detach = () => {
      audio.removeEventListener("timeupdate", progress);
      audio.removeEventListener("pause", progress);
      audio.removeEventListener("ended", ended);
      audio.removeEventListener("error", failed);
    };
    this.audio = audio;
  }

  unlock(): void {
    // A muted play() inside the click grants this element permission to play later.
    const a = this.audio;
    if (!a || !a.paused) return;
    a.muted = true;
    void a
      .play()
      .then(() => a.pause())
      .catch(() => undefined)
      .finally(() => {
        a.muted = false;
      });
  }

  async play(trackId: string): Promise<void> {
    const audio = this.audio;
    if (!audio) throw new EngineError("unknown", "Audius player isn't ready");
    this.active = true;
    audio.src = AudiusEngine.streamUrl(trackId, this.appName);
    const started = new Promise<void>((resolve, reject) => {
      const done = () => {
        clearTimeout(timer);
        audio.removeEventListener("playing", onPlaying);
        audio.removeEventListener("error", onError);
      };
      const onPlaying = () => {
        done();
        resolve();
      };
      const onError = () => {
        done();
        reject(new EngineError("unplayable", "This Audius track can't be streamed"));
      };
      const timer = setTimeout(() => {
        done();
        reject(new EngineError("unplayable", "Audius track didn't start"));
      }, START_TIMEOUT_MS);
      audio.addEventListener("playing", onPlaying);
      audio.addEventListener("error", onError);
    });
    try {
      await audio.play();
    } catch (e) {
      if (e instanceof DOMException && e.name === "NotAllowedError") {
        throw new EngineError("autoplay", "Browser blocked autoplay");
      }
      // Other play() rejections surface through the error event below.
    }
    await started;
  }

  async pause() {
    this.audio?.pause();
  }

  async resume() {
    await this.audio?.play().catch(() => undefined);
  }

  async seek(positionMs: number) {
    if (this.audio) this.audio.currentTime = positionMs / 1000;
  }

  async setVolume(volume: number) {
    if (this.audio) this.audio.volume = Math.max(0, Math.min(1, volume));
  }

  async stop() {
    this.active = false;
    this.audio?.pause();
  }

  async destroy() {
    this.active = false;
    this.detach?.();
    if (this.audio) {
      this.audio.pause();
      this.audio.removeAttribute("src");
      this.audio.load();
    }
    this.audio = null;
  }
}
