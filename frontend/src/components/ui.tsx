import type { ButtonHTMLAttributes, ReactNode } from "react";

export function Card({ title, action, children }: { title?: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="rounded-2xl border border-black/10 p-5 dark:border-white/15">
      {(title || action) && (
        <div className="mb-4 flex items-center justify-between gap-3">
          {title && <h2 className="text-sm font-semibold uppercase tracking-wide opacity-60">{title}</h2>}
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

type Variant = "primary" | "secondary" | "ghost" | "danger";

const VARIANTS: Record<Variant, string> = {
  primary: "bg-foreground text-background hover:opacity-90",
  secondary: "border border-black/15 hover:bg-black/[.04] dark:border-white/20 dark:hover:bg-white/[.06]",
  ghost: "opacity-60 hover:opacity-100",
  danger: "text-red-600 hover:bg-red-500/10",
};

export function Button({
  variant = "secondary",
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return (
    <button
      className={`rounded-full px-4 py-2 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-40 ${VARIANTS[variant]} ${className}`}
      {...props}
    />
  );
}

export function Badge({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: "neutral" | "spotify" | "youtube" | "audius" | "soundcloud" | "accent";
}) {
  const tones = {
    neutral: "bg-black/[.06] dark:bg-white/[.1]",
    spotify: "bg-green-500/15 text-green-700 dark:text-green-400",
    youtube: "bg-red-500/15 text-red-700 dark:text-red-400",
    audius: "bg-fuchsia-500/15 text-fuchsia-700 dark:text-fuchsia-300",
    soundcloud: "bg-orange-500/15 text-orange-700 dark:text-orange-300",
    accent: "bg-violet-500/15 text-violet-700 dark:text-violet-300",
  };
  return (
    <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ${tones[tone]}`}>
      {children}
    </span>
  );
}

type ProviderTone = "spotify" | "youtube" | "audius" | "soundcloud" | "neutral";

export function providerTone(p: string | null | undefined): ProviderTone {
  return p === "spotify" || p === "youtube" || p === "audius" || p === "soundcloud" ? p : "neutral";
}

export const inputClass =
  "w-full rounded-lg border border-black/10 bg-transparent px-3 py-2 text-sm outline-none focus:border-black/30 dark:border-white/15 dark:focus:border-white/40";

export function ErrorNote({ message }: { message: string | null }) {
  if (!message) return null;
  return <p className="rounded-lg bg-red-500/10 px-3 py-2 text-sm text-red-600">{message}</p>;
}
