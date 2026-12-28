"use client";

import Link from "next/link";
import { useState } from "react";

import { Button, Card, ErrorNote, inputClass } from "@/components/ui";
import { api, errorMessage, type Party } from "@/lib/api/client";

/** Host-only: open the party to people with matching taste, and invite matches. */
export function ListingCard({
  party,
  onChange,
}: {
  party: Party;
  onChange: () => void;
}) {
  const current = party.listing ?? { listed: false, note: "", area: "" };
  const [note, setNote] = useState(current.note ?? "");
  const [area, setArea] = useState(current.area ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(listed: boolean) {
    setBusy(true);
    setError(null);
    const { error: err } = await api.PUT("/parties/{code}/listing", {
      params: { path: { code: party.code } },
      body: { listed, note, area },
    });
    setBusy(false);
    if (err) setError(errorMessage(err));
    else onChange();
  }

  return (
    <Card title="Find your tribe">
      <div className="space-y-3 text-sm">
        <label className="flex items-center gap-2 font-medium">
          <input
            type="checkbox"
            checked={!!current.listed}
            disabled={busy}
            onChange={(e) => save(e.target.checked)}
          />
          Let people with matching taste join
        </label>
        <p className="text-xs opacity-60">
          Listed parties show up for people whose music fits, with your note
          below. They can join straight in.
        </p>
        <input
          className={inputClass}
          placeholder="When & where (e.g. Sat 8pm, rooftop)"
          value={note}
          maxLength={200}
          onChange={(e) => setNote(e.target.value)}
          aria-label="Listing note"
        />
        <input
          className={inputClass}
          placeholder="Area (optional)"
          value={area}
          maxLength={80}
          onChange={(e) => setArea(e.target.value)}
          aria-label="Listing area"
        />
        <div className="flex flex-wrap items-center gap-3">
          <Button disabled={busy} onClick={() => save(!!current.listed)}>
            Save
          </Button>
          <Link
            href={`/tribe?party=${party.code}`}
            className="text-sm underline opacity-80 hover:opacity-100"
          >
            Invite people like you →
          </Link>
        </div>
        <ErrorNote message={error} />
      </div>
    </Card>
  );
}
