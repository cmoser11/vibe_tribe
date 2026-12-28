"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { Button, Card, ErrorNote, inputClass } from "@/components/ui";
import { api, errorMessage, type Me } from "@/lib/api/client";

export default function Home() {
  const router = useRouter();
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const [partyName, setPartyName] = useState("");
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.GET("/auth/me").then(({ data }) => setMe(data ?? null), () => setMe(null));
  }, []);

  async function create() {
    setBusy(true);
    setError(null);
    const { data, error: err } = await api
      .POST("/parties", { body: { name: partyName.trim() || "Party", display_name: me ? null : name } })
      .catch((e: unknown) => ({ data: undefined, error: e }));
    setBusy(false);
    if (data) router.push(`/party/${data.code}`);
    else setError(errorMessage(err));
  }

  const cleanCode = code.toUpperCase().replace(/[^A-Z0-9]/g, "");

  return (
    <main className="mx-auto w-full max-w-4xl px-5 py-16">
      <header className="mb-12 max-w-2xl">
        <h1 className="text-4xl font-semibold tracking-tight">Vibe Tribe</h1>
        <p className="mt-3 text-lg opacity-70">
          Everyone brings their music from Spotify, YouTube Music, indie favorites on Audius, or a pasted list. We build one playlist the whole room
          will like, play it through everyone&apos;s own accounts, and help you discover new artists together.
        </p>
      </header>

      <div className="grid gap-6 md:grid-cols-2">
        <Card title="Host a party">
          <form
            className="space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              void create();
            }}
          >
            <input
              className={inputClass}
              placeholder="Party name (e.g. Friday at Alex's)"
              value={partyName}
              onChange={(e) => setPartyName(e.target.value)}
              maxLength={120}
            />
            {me === null && (
              <input
                className={inputClass}
                placeholder="Your name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                maxLength={100}
              />
            )}
            {me && <p className="text-sm opacity-60">Hosting as {me.display_name}</p>}
            <Button
              variant="primary"
              className="w-full"
              disabled={busy || me === undefined || (me === null && !name.trim())}
            >
              {busy ? "Creating…" : "Create party"}
            </Button>
            <ErrorNote message={error} />
          </form>
        </Card>

        <Card title="Join a party">
          <form
            className="space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              if (cleanCode.length === 6) router.push(`/party/${cleanCode}`);
            }}
          >
            <input
              className={`${inputClass} font-mono text-lg tracking-[0.3em] uppercase`}
              placeholder="CODE"
              value={code}
              onChange={(e) => setCode(e.target.value)}
              maxLength={8}
              aria-label="Party code"
            />
            <Button className="w-full" disabled={cleanCode.length !== 6}>
              Join
            </Button>
            <p className="text-xs opacity-60">Or scan the host&apos;s QR code.</p>
          </form>
        </Card>
      </div>

      <Link
        href="/tribe"
        className="mt-6 flex items-center justify-between rounded-2xl border border-black/10 p-5 hover:bg-black/[.03] dark:border-white/15 dark:hover:bg-white/[.04]"
      >
        <span>
          <span className="block font-medium">Find your tribe</span>
          <span className="text-sm opacity-70">Meet people with your taste in music and find parties that fit.</span>
        </span>
        <span aria-hidden>→</span>
      </Link>

      <p className="mt-10 text-sm opacity-60">
        Just want to try the blending?{" "}
        <Link href="/lab" className="underline">
          Open the Blend Lab
        </Link>
        .
      </p>
    </main>
  );
}
