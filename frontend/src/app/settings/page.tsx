import type { Metadata } from "next";
import { Suspense } from "react";

import { SettingsView } from "@/components/SettingsView";

export const metadata: Metadata = { title: "Settings · Vibe Tribe" };

export default function SettingsPage() {
  return (
    <main className="mx-auto w-full max-w-2xl px-5 py-10">
      <Suspense
        fallback={
          <p className="py-16 text-center text-sm opacity-60">Loading…</p>
        }
      >
        <SettingsView />
      </Suspense>
    </main>
  );
}
