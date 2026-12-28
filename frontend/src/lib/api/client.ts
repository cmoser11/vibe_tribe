import createClient from "openapi-fetch";

import type { components, paths } from "./schema";

/**
 * Local dev uses 127.0.0.1 for both the app and the API: Spotify only accepts
 * 127.0.0.1 redirect URIs, and the session cookie must stay on one site.
 */
export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

/** Typed client for the FastAPI backend. Regenerate types with `scripts/gen-api.sh`. */
export const api = createClient<paths>({ baseUrl: API_URL, credentials: "include" });

export type Schemas = components["schemas"];
export type BlendRequest = Schemas["BlendRequest"];
export type BlendResponse = Schemas["BlendResponse"];
export type BlendEntry = Schemas["app__api__blend__EntryOut"];
export type Party = Schemas["PartyOut"];
export type PartyMember = Schemas["MemberOut"];
export type PartyEntry = Schemas["app__api__parties__EntryOut"];
export type Playlist = Schemas["PlaylistOut"];
export type Me = Schemas["app__api__auth__MeOut"];
export type Provider = "spotify" | "youtube";

export const PROVIDERS: Provider[] = ["spotify", "youtube"];
export const PROVIDER_LABEL: Record<string, string> = {
  spotify: "Spotify",
  youtube: "YouTube",
  audius: "Audius",
  soundcloud: "SoundCloud",
  apple: "Apple Music",
  manual: "Pasted",
};

/** Full-page redirect into the provider's sign-in, coming back to `returnTo`. */
export function loginUrl(provider: Provider, returnTo: string): string {
  return `${API_URL}/auth/${provider}/login?return_to=${encodeURIComponent(returnTo)}`;
}

export function partySocketUrl(code: string): string {
  return `${API_URL.replace(/^http/, "ws")}/parties/${code}/ws`;
}

/** FastAPI errors come back as {detail: string | [{msg}]}. */
export function errorMessage(err: unknown): string {
  if (err && typeof err === "object" && "detail" in err) {
    const detail = (err as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return detail.map((d) => d?.msg ?? String(d)).join("; ");
  }
  return err instanceof Error ? err.message : "Something went wrong";
}
