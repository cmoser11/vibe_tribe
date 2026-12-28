"use client";

import { useState } from "react";

import { api, type BlendResponse } from "@/lib/api/client";

type Guest = { id: number; name: string; text: string };

const SAMPLE: Guest[] = [
  {
    id: 1,
    name: "Alex",
    text: "Tame Impala - The Less I Know the Better\nArctic Monkeys - Do I Wanna Know?\nThe Strokes - Reptilia\nThe Killers - Mr. Brightside\nArctic Monkeys - 505",
  },
  {
    id: 2,
    name: "Bea",
    text: "Tame Impala - The Less I Know The Better (Official Video)\nPhoebe Bridgers - Kyoto\nDua Lipa - Levitating (feat. DaBaby)\nThe Killers - Mr. Brightside\nDua Lipa - Physical",
  },
  {
    id: 3,
    name: "Cam",
    text: "Kendrick Lamar - HUMBLE.\nTyler, The Creator - EARFQUAKE\nTame Impala - The Less I Know The Better\nThe Strokes - Reptilia\nKendrick Lamar - Money Trees",
  },
];

export default function BlendLab() {
  const [guests, setGuests] = useState<Guest[]>(SAMPLE);
  const [length, setLength] = useState(12);
  const [result, setResult] = useState<BlendResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const update = (id: number, patch: Partial<Guest>) =>
    setGuests((gs) => gs.map((g) => (g.id === id ? { ...g, ...patch } : g)));

  async function generate() {
    setLoading(true);
    setError(null);
    const { data, error: err } = await api
      .POST("/blend/preview", {
        body: {
          length,
          require_playable: false,
          members: guests.map((g) => ({
            member_id: g.name.trim() || `Guest ${g.id}`,
            pasted_text: g.text,
          })),
        },
      })
      .catch((e: unknown) => ({ data: undefined, error: e }));
    setLoading(false);
    if (data) setResult(data);
    else setError(typeof err === "object" ? JSON.stringify(err) : String(err));
  }

  return (
    <main className="mx-auto w-full max-w-5xl px-6 py-12">
      <header className="mb-10">
        <h1 className="text-3xl font-semibold tracking-tight">Vibe Tribe · Blend Lab</h1>
        <p className="mt-2 max-w-2xl text-sm opacity-70">
          Paste each guest&apos;s songs (one &ldquo;Artist - Title&rdquo; per line) and get one
          playlist that fits everyone. Account linking for Spotify, YouTube Music and Apple
          Music is coming. This page tests the blend engine.
        </p>
      </header>

      <section className="grid gap-4 md:grid-cols-3">
        {guests.map((g) => (
          <div key={g.id} className="rounded-xl border border-black/10 p-4 dark:border-white/15">
            <div className="mb-2 flex items-center gap-2">
              <input
                className="w-full bg-transparent font-medium outline-none"
                value={g.name}
                onChange={(e) => update(g.id, { name: e.target.value })}
                aria-label="Guest name"
              />
              {guests.length > 1 && (
                <button
                  className="text-xs opacity-50 hover:opacity-100"
                  onClick={() => setGuests((gs) => gs.filter((x) => x.id !== g.id))}
                >
                  Remove
                </button>
              )}
            </div>
            <textarea
              className="h-40 w-full resize-y rounded-md bg-black/[.03] p-2 font-mono text-xs outline-none dark:bg-white/[.06]"
              value={g.text}
              onChange={(e) => update(g.id, { text: e.target.value })}
              aria-label={`${g.name}'s songs`}
            />
          </div>
        ))}
      </section>

      <div className="mt-4 flex flex-wrap items-center gap-4">
        <button
          className="rounded-full border border-black/15 px-4 py-2 text-sm dark:border-white/20"
          onClick={() =>
            setGuests((gs) => [
              ...gs,
              { id: Math.max(0, ...gs.map((g) => g.id)) + 1, name: `Guest ${gs.length + 1}`, text: "" },
            ])
          }
        >
          + Add guest
        </button>
        <label className="flex items-center gap-2 text-sm">
          Length
          <input
            type="number"
            min={1}
            max={500}
            value={length}
            onChange={(e) => setLength(Number(e.target.value) || 1)}
            className="w-16 rounded-md bg-black/[.03] px-2 py-1 dark:bg-white/[.06]"
          />
        </label>
        <button
          className="ml-auto rounded-full bg-foreground px-5 py-2 text-sm font-medium text-background disabled:opacity-50"
          onClick={generate}
          disabled={loading}
        >
          {loading ? "Blending…" : "Blend playlist"}
        </button>
      </div>

      {error && (
        <p className="mt-6 rounded-md bg-red-500/10 p-3 text-sm text-red-600">
          Couldn&apos;t reach the API. Is the backend running on port 8000? {error}
        </p>
      )}

      {result && (
        <section className="mt-10">
          <div className="mb-3 flex flex-wrap gap-3 text-sm">
            {Object.entries(result.member_counts).map(([name, n]) => (
              <span key={name} className="rounded-full bg-black/[.05] px-3 py-1 dark:bg-white/[.08]">
                {name}: {n}
              </span>
            ))}
            <span className="opacity-60">
              {result.candidates_considered} unique songs considered
            </span>
          </div>
          {Object.keys(result.rejected_lines).length > 0 && (
            <p className="mb-3 text-sm text-amber-600">
              Couldn&apos;t read:{" "}
              {Object.entries(result.rejected_lines)
                .map(([who, lines]) => `${who}: ${lines.join(", ")}`)
                .join(" · ")}
            </p>
          )}
          <ol className="divide-y divide-black/5 rounded-xl border border-black/10 dark:divide-white/10 dark:border-white/15">
            {result.entries.map((e) => (
              <li key={e.track_id} className="flex items-center gap-4 px-4 py-3 text-sm">
                <span className="w-6 text-right tabular-nums opacity-40">{e.position + 1}</span>
                <div className="min-w-0 flex-1">
                  <div className="truncate font-medium">{e.title}</div>
                  <div className="truncate opacity-60">{e.artists.join(", ")}</div>
                </div>
                <div className="hidden text-right text-xs opacity-60 sm:block">
                  <div>{e.owners.join(" · ")}</div>
                  <div>{e.reason}</div>
                </div>
              </li>
            ))}
          </ol>
        </section>
      )}
    </main>
  );
}
