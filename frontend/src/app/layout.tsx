import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import Link from "next/link";
import "./globals.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Vibe Tribe",
  description: "Blend everyone's music into one party playlist",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col">
        <div className="flex-1">{children}</div>
        <footer className="mx-auto flex w-full max-w-5xl flex-wrap gap-x-5 gap-y-1 px-5 py-6 text-xs opacity-60">
          <span>Vibe Tribe</span>
          <Link href="/tribe" className="hover:underline">
            Find your tribe
          </Link>
          <Link href="/settings" className="hover:underline">
            Settings
          </Link>
          <Link href="/privacy" className="hover:underline">
            Privacy
          </Link>
          <Link href="/terms" className="hover:underline">
            Terms
          </Link>
        </footer>
      </body>
    </html>
  );
}
