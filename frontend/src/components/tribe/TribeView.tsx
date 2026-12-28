"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { Badge, Button, Card, ErrorNote, inputClass } from "@/components/ui";
import { api, errorMessage, type Schemas } from "@/lib/api/client";

type Profile = Schemas["ProfileOut"];
type Person = Schemas["PersonOut"];
type PartyMatch = Schemas["PartyMatchOut"];
type Invite = Schemas["MyInviteOut"];
type MyParty = Schemas["MyPartyOut"];

const pct = (score: number) => `${Math.round(score * 100)}%`;

/**
 * Find your tribe: an opt-in taste profile, people who like what you like, parties
 * listed by hosts, and invites. Everything here is mutual and can be switched off.
 */
export function TribeView() {
  const router = useRouter();
  const params = useSearchParams();
  const [profile, setProfile] = useState<Profile | null>(null);
  const [signedOut, setSignedOut] = useState(false);
  const [people, setPeople] = useState<Person[] | null>(null);
  const [partyMatches, setPartyMatches] = useState<PartyMatch[]>([]);
  const [invites, setInvites] = useState<Invite[]>([]);
  const [hosted, setHosted] = useState<MyParty[]>([]);
  const [inviteTo, setInviteTo] = useState<string>(
    params.get("party")?.toUpperCase() ?? "",
  );
  const [statuses, setStatuses] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [form, setForm] = useState({ display_name: "", area: "", about: "" });

  const loadPeople = useCallback(async (party: string, visible: boolean) => {
    if (!visible) return setPeople(null);
    const { data } = await api.GET("/match/people", {
      params: { query: party ? { party } : {} },
    });
    setPeople(data ?? []);
    setStatuses(
      Object.fromEntries(
        (data ?? [])
          .filter((p) => p.invite_status)
          .map((p) => [p.user_id, p.invite_status!]),
      ),
    );
  }, []);

  const loadAll = useCallback(async () => {
    const { data: p, response } = await api.GET("/me/profile");
    if (response.status === 401) return setSignedOut(true);
    if (!p) return;
    setProfile(p);
    setForm({ display_name: p.display_name, area: p.area, about: p.about });
    const [parties, inv, mine] = await Promise.all([
      api.GET("/match/parties"),
      api.GET("/me/invites"),
      api.GET("/me/parties"),
    ]);
    setPartyMatches(parties.data ?? []);
    setInvites(inv.data ?? []);
    const hostedParties = (mine.data ?? []).filter((x) => x.is_host);
    setHosted(hostedParties);
    const target = hostedParties.some((x) => x.code === inviteTo)
      ? inviteTo
      : (hostedParties[0]?.code ?? "");
    setInviteTo(target);
    await loadPeople(target, p.discoverable);
  }, [inviteTo, loadPeople]);

  useEffect(() => {
    // Initial load only; later refreshes are explicit.
    void Promise.resolve().then(loadAll);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function act(
    key: string,
    fn: () => Promise<{ error?: unknown }>,
    after?: () => unknown,
  ) {
    setBusy(key);
    setError(null);
    const res = await fn().catch((e: unknown) => ({ error: e }));
    setBusy(null);
    if (res.error) return setError(errorMessage(res.error));
    await after?.();
  }

  const saveProfile = (discoverable: boolean) =>
    act(
      "profile",
      () => api.PUT("/me/profile", { body: { discoverable, ...form } }),
      loadAll,
    );

  const deleteProfile = () =>
    act(
      "delete",
      () => api.DELETE("/me/profile"),
      async () => {
        setPeople(null);
        await loadAll();
      },
    );

  if (signedOut) {
    return (
      <div className="mx-auto max-w-md py-16 text-center">
        <h1 className="text-2xl font-semibold">Find your tribe</h1>
        <p className="mt-3 opacity-70">
          Host or join a party and add some music first. Your taste profile is
          built from the songs you bring.
        </p>
        <Link
          href="/"
          className="mt-6 inline-block rounded-full bg-foreground px-5 py-2 text-sm font-medium text-background"
        >
          Get started
        </Link>
      </div>
    );
  }
  if (!profile)
    return <p className="py-16 text-center text-sm opacity-60">Loading…</p>;

  return (
    <div className="space-y-6">
      <header>
        <Link href="/" className="text-sm opacity-60 hover:opacity-100">
          Vibe Tribe
        </Link>
        <h1 className="text-3xl font-semibold tracking-tight">
          Find your tribe
        </h1>
        <p className="mt-1 text-sm opacity-70">
          Meet people who like what you like, and find parties that fit.
        </p>
      </header>
      <ErrorNote message={error} />

      {invites.length > 0 && (
        <Card title={`Invites (${invites.length})`}>
          <ul className="divide-y divide-black/5 dark:divide-white/10">
            {invites.map((i) => (
              <li
                key={i.id}
                className="flex flex-wrap items-center gap-3 py-3 text-sm"
              >
                <div className="min-w-0 flex-1">
                  <div className="font-medium">{i.party_name}</div>
                  <div className="text-xs opacity-60">
                    From {i.from_name}
                    {i.note && ` · ${i.note}`}
                  </div>
                </div>
                <Button
                  variant="primary"
                  disabled={!!busy}
                  onClick={() =>
                    act(
                      `inv-${i.id}`,
                      () =>
                        api.POST("/me/invites/{invite_id}", {
                          params: { path: { invite_id: i.id } },
                          body: { accept: true },
                        }),
                      () => router.push(`/party/${i.party_code}`),
                    )
                  }
                >
                  Join
                </Button>
                <Button
                  variant="ghost"
                  disabled={!!busy}
                  onClick={() =>
                    act(
                      `inv-${i.id}`,
                      () =>
                        api.POST("/me/invites/{invite_id}", {
                          params: { path: { invite_id: i.id } },
                          body: { accept: false },
                        }),
                      loadAll,
                    )
                  }
                >
                  No thanks
                </Button>
              </li>
            ))}
          </ul>
        </Card>
      )}

      <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
        <div className="space-y-6">
          <Card
            title="People like you"
            action={
              profile.discoverable && hosted.length > 0 ? (
                <label className="flex items-center gap-2 text-xs">
                  Invite to
                  <select
                    className="rounded-md border border-black/15 bg-transparent px-2 py-1 dark:border-white/20"
                    value={inviteTo}
                    onChange={(e) => {
                      setInviteTo(e.target.value);
                      void loadPeople(e.target.value, true);
                    }}
                  >
                    {hosted.map((h) => (
                      <option key={h.code} value={h.code}>
                        {h.name}
                      </option>
                    ))}
                  </select>
                </label>
              ) : undefined
            }
          >
            {!profile.discoverable ? (
              <p className="text-sm opacity-70">
                Turn on your profile to see people with similar taste. Only
                people who&apos;ve turned theirs on can see you.
              </p>
            ) : people === null ? (
              <p className="text-sm opacity-60">Loading…</p>
            ) : people.length === 0 ? (
              <p className="text-sm opacity-70">
                No matches yet. As more people bring their music, they&apos;ll
                show up here.
              </p>
            ) : (
              <ul className="space-y-3">
                {people.map((p) => {
                  const status = statuses[p.user_id];
                  return (
                    <li
                      key={p.user_id}
                      className="rounded-xl border border-black/10 p-4 dark:border-white/15"
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-medium">{p.display_name}</span>
                        {p.area && (
                          <span className="text-xs opacity-60">{p.area}</span>
                        )}
                        <span className="ml-auto text-sm font-semibold tabular-nums">
                          {pct(p.score)} match
                        </span>
                      </div>
                      {p.about && (
                        <p className="mt-1 text-sm opacity-80">{p.about}</p>
                      )}
                      {p.shared_artists.length > 0 && (
                        <p className="mt-2 text-sm">
                          <span className="opacity-60">You both like </span>
                          {p.shared_artists.join(", ")}
                        </p>
                      )}
                      {p.shared_tags.length > 0 && (
                        <div className="mt-2 flex flex-wrap gap-1">
                          {p.shared_tags.map((t) => (
                            <Badge key={t}>#{t}</Badge>
                          ))}
                        </div>
                      )}
                      <div className="mt-3 flex items-center gap-2">
                        {inviteTo && (
                          <Button
                            variant={status ? "ghost" : "primary"}
                            className="px-3 py-1"
                            disabled={!!busy || !!status}
                            onClick={() =>
                              act(
                                `invite-${p.user_id}`,
                                () =>
                                  api.POST("/parties/{code}/invites", {
                                    params: { path: { code: inviteTo } },
                                    body: { user_id: p.user_id },
                                  }),
                                () =>
                                  setStatuses((s) => ({
                                    ...s,
                                    [p.user_id]: "pending",
                                  })),
                              )
                            }
                          >
                            {status === "accepted"
                              ? "Joined ✓"
                              : status
                                ? "Invited"
                                : busy === `invite-${p.user_id}`
                                  ? "Inviting…"
                                  : "Invite to party"}
                          </Button>
                        )}
                        <Button
                          variant="ghost"
                          className="px-3 py-1 text-xs"
                          disabled={!!busy}
                          onClick={() =>
                            act(
                              `hide-${p.user_id}`,
                              () =>
                                api.POST("/match/people/{user_id}/hide", {
                                  params: { path: { user_id: p.user_id } },
                                }),
                              () =>
                                setPeople((list) =>
                                  (list ?? []).filter(
                                    (x) => x.user_id !== p.user_id,
                                  ),
                                ),
                            )
                          }
                        >
                          Hide
                        </Button>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </Card>

          <Card title="Parties for you">
            {partyMatches.length === 0 ? (
              <p className="text-sm opacity-70">
                No open parties right now. Hosts can list theirs from the party
                page.
              </p>
            ) : (
              <ul className="divide-y divide-black/5 dark:divide-white/10">
                {partyMatches.map((p) => (
                  <li
                    key={p.code}
                    className="flex flex-wrap items-center gap-3 py-3 text-sm"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <span className="font-medium">{p.name}</span>
                        <span className="text-xs opacity-60">
                          hosted by {p.host_name} · {p.members}{" "}
                          {p.members === 1 ? "person" : "people"}
                        </span>
                      </div>
                      {(p.note || p.area) && (
                        <div className="text-xs opacity-70">
                          {[p.note, p.area].filter(Boolean).join(" · ")}
                        </div>
                      )}
                      {p.shared_artists.length > 0 && (
                        <div className="text-xs opacity-70">
                          You&apos;d hear{" "}
                          {p.shared_artists.slice(0, 3).join(", ")}
                        </div>
                      )}
                    </div>
                    <span className="font-semibold tabular-nums">
                      {pct(p.score)}
                    </span>
                    <Button
                      variant="primary"
                      disabled={!!busy}
                      onClick={() =>
                        act(
                          `join-${p.code}`,
                          () =>
                            api.POST("/match/parties/{code}/join", {
                              params: { path: { code: p.code } },
                            }),
                          () => router.push(`/party/${p.code}`),
                        )
                      }
                    >
                      Join
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>

        <Card title="Your profile">
          <div className="space-y-3 text-sm">
            <label className="flex items-center gap-2 font-medium">
              <input
                type="checkbox"
                checked={profile.discoverable}
                disabled={!!busy}
                onChange={(e) => saveProfile(e.target.checked)}
              />
              Let people with similar taste find me
            </label>
            <input
              className={inputClass}
              placeholder="Name people see"
              value={form.display_name}
              maxLength={100}
              onChange={(e) =>
                setForm({ ...form, display_name: e.target.value })
              }
              aria-label="Name people see"
            />
            <input
              className={inputClass}
              placeholder="Area (e.g. East London) — optional"
              value={form.area}
              maxLength={80}
              onChange={(e) => setForm({ ...form, area: e.target.value })}
              aria-label="Area"
            />
            <textarea
              className={`${inputClass} h-20`}
              placeholder="A line about you — optional"
              value={form.about}
              maxLength={280}
              onChange={(e) => setForm({ ...form, about: e.target.value })}
              aria-label="About you"
            />
            <Button
              disabled={!!busy}
              onClick={() => saveProfile(profile.discoverable)}
            >
              {busy === "profile" ? "Saving…" : "Save"}
            </Button>

            <div className="border-t border-black/10 pt-3 dark:border-white/15">
              <div className="mb-1 font-medium">Your taste</div>
              {profile.song_count === 0 ? (
                <p className="opacity-70">
                  Add music to a party to build your taste.
                </p>
              ) : (
                <>
                  <p className="opacity-80">{profile.top_artists.join(", ")}</p>
                  {profile.top_tags.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1">
                      {profile.top_tags.map((t) => (
                        <Badge key={t}>#{t}</Badge>
                      ))}
                    </div>
                  )}
                  <p className="mt-2 text-xs opacity-60">
                    From {profile.song_count} songs you&apos;ve added to
                    parties. Audius songs aren&apos;t kept, so they don&apos;t
                    count.
                  </p>
                </>
              )}
            </div>
            {profile.exists && (
              <Button
                variant="ghost"
                className="px-0 text-xs opacity-70"
                disabled={!!busy}
                onClick={deleteProfile}
              >
                Delete my profile
              </Button>
            )}
          </div>
        </Card>
      </div>
    </div>
  );
}
