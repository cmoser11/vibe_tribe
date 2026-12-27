import createClient from "openapi-fetch";

import type { components, paths } from "./schema";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/** Typed client for the FastAPI backend. Regenerate types with `scripts/gen-api.sh`. */
export const api = createClient<paths>({ baseUrl: API_URL, credentials: "include" });

export type BlendRequest = components["schemas"]["BlendRequest"];
export type BlendResponse = components["schemas"]["BlendResponse"];
export type BlendEntry = components["schemas"]["EntryOut"];
