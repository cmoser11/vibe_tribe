import { describe, expect, it } from "vitest";

import { youtubeRelayUrl } from "./youtubeEngine";

describe("youtubeRelayUrl", () => {
  it("relays through localhost on raw-IP dev origins", () => {
    expect(youtubeRelayUrl({ hostname: "127.0.0.1", port: "3000", protocol: "http:" })).toBe(
      "http://localhost:3000/yt-relay.html",
    );
    expect(youtubeRelayUrl({ hostname: "[::1]", port: "", protocol: "http:" })).toBe("http://localhost/yt-relay.html");
  });

  it("embeds directly on real hostnames", () => {
    expect(youtubeRelayUrl({ hostname: "localhost", port: "3000", protocol: "http:" })).toBeNull();
    expect(youtubeRelayUrl({ hostname: "vibetribe.app", port: "", protocol: "https:" })).toBeNull();
  });
});
