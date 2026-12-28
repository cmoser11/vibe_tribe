import type { ReactNode } from "react";
import Link from "next/link";

/** Shared layout for the privacy policy and terms. */
export const CONTACT_EMAIL =
  process.env.NEXT_PUBLIC_CONTACT_EMAIL || "privacy@example.com";
const REVIEWED = process.env.NEXT_PUBLIC_LEGAL_REVIEWED === "true";

export function LegalPage({
  title,
  updated,
  children,
}: {
  title: string;
  updated: string;
  children: ReactNode;
}) {
  return (
    <main className="mx-auto w-full max-w-2xl px-5 py-10">
      <Link href="/" className="text-sm opacity-60 hover:opacity-100">
        Vibe Tribe
      </Link>
      <h1 className="mt-1 text-3xl font-semibold tracking-tight">{title}</h1>
      <p className="mt-1 text-sm opacity-60">Last updated {updated}</p>
      {!REVIEWED && (
        <p className="mt-4 rounded-lg bg-amber-500/15 px-3 py-2 text-sm text-amber-800 dark:text-amber-300">
          Draft: have this reviewed by a lawyer before launch, then set
          NEXT_PUBLIC_LEGAL_REVIEWED=true.
        </p>
      )}
      <div className="mt-8 space-y-6 text-[15px] leading-relaxed [&_a]:underline [&_h2]:mb-2 [&_h2]:text-lg [&_h2]:font-semibold [&_li]:ml-5 [&_li]:list-disc [&_ul]:space-y-1">
        {children}
      </div>
    </main>
  );
}
