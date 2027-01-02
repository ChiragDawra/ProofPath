"use client";

import { useEffect, useState } from "react";
import { goals, plural } from "@/lib/format";
import { useJourney } from "@/lib/journey";
import { toApiError, type ApiError } from "@/lib/api";
import type { RescanResult } from "@/lib/types";
import { Chip, Icon, Problem, Proof } from "./ui";

export function Rescan() {
  const { rescan } = useJourney();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  async function check() {
    setBusy(true);
    setError(null);
    try {
      await rescan();
      window.scrollTo({ top: 0 });
    } catch (e) {
      setError(toApiError(e));
    }
    setBusy(false);
  }

  return (
    <div className="rescan">
      <button type="button" className="button" onClick={check} disabled={busy}>
        <Icon name="again" />
        {busy ? "Checking GitHub" : "Check my progress"}
      </button>
      {error && <Problem error={error} retry={check} />}
    </div>
  );
}

/** What the last re-scan found. Stays until the user closes it. */
export function News() {
  const { news, closeNews } = useJourney();
  if (!news) return null;
  return (
    <section className="news" aria-live="polite">
      <button type="button" className="close" onClick={closeNews} aria-label="Close">
        <Icon name="close" size={18} />
      </button>
      {news.flips.length ? <Proven news={news} /> : <NothingNew news={news} />}
      {news.regressions.map((r) => (
        <p key={r.skill_id}>
          <strong>{r.skill} moved back to {r.to}.</strong> The file that proved it is gone from your
          public repos.
        </p>
      ))}
    </section>
  );
}

function Proven({ news }: { news: RescanResult }) {
  const { journey } = useJourney();
  const names = news.flips.map((f) => f.skill);
  const title = new Intl.ListFormat("en-GB").format(names);
  const first = news.flips[0];
  const proof = journey?.skills
    .find((s) => s.id === first.skill_id)
    ?.evidence.find((e) => e.id === first.evidence_id);
  const done = news.objectives_completed.length;
  return (
    <div className="proven-news">
      <div>
        <div className="headline">
          <h2>
            {title} {names.length === 1 ? "is" : "are"} now proven
          </h2>
          <div className="flip">
            <Chip status={first.from} />
            <Chip status="proven" />
          </div>
        </div>
        {proof && <Proof evidence={proof} dark />}
      </div>
      <div>
        <p className="jump">
          <span>{news.readiness_before}%</span>
          <Icon name="arrow" size={20} />
          <strong>
            <CountUp from={news.readiness_before} to={news.readiness_after} />%
          </strong>
        </p>
        <p>
          {news.repos_changed} of {plural(news.repos_checked, "repo")} had changed.
          {done > 0 && ` ${plural(done, "goal")} done.`}
        </p>
      </div>
    </div>
  );
}

function NothingNew({ news }: { news: RescanResult }) {
  const { journey } = useJourney();
  const waiting = goals(journey?.plan)
    .filter((o) => o.done_by === "push" && o.status !== "done" && o.build_task)
    .filter((o, i, all) => all.findIndex((x) => x.skill_id === o.skill_id) === i)
    .slice(0, 3);
  return (
    <>
      <h2>No new evidence yet</h2>
      <p>
        {news.repos_changed
          ? `${plural(news.repos_changed, "repo")} had changed, but nothing in them proves a new skill.`
          : `None of your ${plural(news.repos_checked, "repo")} changed since the last check.`}
      </p>
      {waiting.length > 0 && (
        <ul className="counts">
          {waiting.map((o) => (
            <li key={o.id}>
              <strong>{o.skill} turns Proven when:</strong> {o.build_task!.proves_when}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function CountUp({ from, to }: { from: number; to: number }) {
  const [shown, setShown] = useState(from);
  useEffect(() => {
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const start = performance.now() + (still ? -2000 : 700);
    let frame = requestAnimationFrame(function tick(now) {
      const part = Math.min(1, Math.max(0, (now - start) / 900));
      setShown(Math.round(from + (to - from) * (1 - (1 - part) ** 3)));
      if (part < 1) frame = requestAnimationFrame(tick);
    });
    return () => cancelAnimationFrame(frame);
  }, [from, to]);
  return <>{shown}</>;
}

