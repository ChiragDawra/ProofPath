"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { Field, Icon, Problem } from "@/components/ui";
import { api, toApiError, type ApiError } from "@/lib/api";
import { plural } from "@/lib/format";
import { useJourney } from "@/lib/journey";
import type { Journey } from "@/lib/types";

const STEPS = [
  { name: "Resume and job post read", note: "" },
  {
    name: "Checking your public repos",
    note: "Reading files and who committed them. This usually takes 20 to 40 seconds.",
  },
  { name: "Working out your score", note: "" },
  { name: "Writing your plan", note: "Fitting goals into your weeks. About 5 seconds." },
];
const AT: Record<Journey["stage"], number> = { created: 1, profiled: 2, scored: 3, planned: 4 };
const wait = (ms: number) => new Promise((done) => setTimeout(done, ms));

function Building() {
  const router = useRouter();
  const again = useSearchParams().has("again");
  const { refresh, addNotices, journey, state, error: loadError } = useJourney();
  const [step, setStep] = useState(1);
  const [repos, setRepos] = useState<number | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const running = useRef(false);

  const run = useCallback(async () => {
    if (running.current) return;
    running.current = true;
    setError(null);
    // The server may have finished a step whose answer got lost, so always ask where it is.
    let checkAgain = again;
    let failures = 0;
    for (;;) {
      const now = await refresh();
      if (!now) break;
      const at = checkAgain ? 1 : AT[now.stage];
      setStep(at);
      if (at === 4) {
        router.replace("/map");
        return;
      }
      try {
        if (at === 1) {
          const result = await api.profile();
          checkAgain = false;
          setRepos(result.repos_checked);
          addNotices([
            ...(result.warnings ?? []),
            ...(result.repos_checked ? [] : ["No public repos found. Your plan will help you build some."]),
          ]);
        } else if (at === 2) await api.gaps();
        else await api.plan();
        failures = 0;
      } catch (e) {
        const problem = toApiError(e);
        // The step may still be running on the server, for example after a lost connection.
        const tries = { already_running: 12, network: 3 }[problem.code] ?? 0;
        if (failures++ < tries) {
          await wait(problem.code === "network" ? 2000 : 5000);
          continue;
        }
        setError(problem);
        break;
      }
    }
    running.current = false;
  }, [again, refresh, addNotices, router]);

  useEffect(() => {
    void run();
  }, [run]);

  useEffect(() => {
    if (state === "none") router.replace("/");
  }, [state, router]);

  const problem = error ?? loadError;
  return (
    <main className="split">
      <Field
        title={`Checking what ${journey?.github_username ?? "your account"} can prove`}
        lead="Everything found so far is saved, even if you close this page."
      />
      <section className="aside">
        <ol className="steps">
          {STEPS.map(({ name, note }, i) => {
            const look = i < step ? "done" : i === step && !problem ? "now" : "next";
            const found = i === 1 && repos !== null ? `${plural(repos, "public repo")} checked` : "";
            return (
              <li key={name} className={look} aria-current={look === "now" ? "step" : undefined}>
                <span className="dot">{look === "done" && <Icon name="check" />}</span>
                <div>
                  <strong>{name}</strong>
                  {look === "now" && note && <p>{note}</p>}
                  {look === "done" && found && <p>{found}</p>}
                </div>
              </li>
            );
          })}
        </ol>
        <p className="hidden" role="status">
          {STEPS[Math.min(step, 3)].name}
        </p>
        {problem && <Problem error={problem} retry={run} />}
      </section>
    </main>
  );
}

export default function Page() {
  return (
    <Suspense>
      <Building />
    </Suspense>
  );
}
