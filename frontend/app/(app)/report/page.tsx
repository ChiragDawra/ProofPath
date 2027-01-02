"use client";

import { useCallback, useEffect, useState } from "react";
import { Key, ScoreBar } from "@/components/score";
import { Chip, FileLink, Problem, Working } from "@/components/ui";
import { api, toApiError, type ApiError } from "@/lib/api";
import { plural, proofs } from "@/lib/format";
import { useJourney } from "@/lib/journey";
import type { Report } from "@/lib/types";

export default function ReportPage() {
  const { journey, news } = useJourney();
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      setReport(await api.report());
    } catch (e) {
      setError(toApiError(e));
    }
  }, []);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reads the report from the server
    void load();
  }, [load, news]);

  if (error) return <Problem error={error} retry={load} />;
  if (!report || !journey?.gaps) return <Working>Writing your report</Working>;

  const first = report.history[0]?.readiness ?? report.readiness;
  const change = report.readiness - first;
  const struggling = Object.entries(report.struggling);
  return (
    <>
      <div className="title">
        <div>
          <h1>
            {journey.github_username} is {report.readiness}% ready for {journey.role_title}
          </h1>
          <p>
            Based on the public GitHub account {journey.github_username}: {report.based_on}. ProofPath
            does not check who owns the account.
          </p>
        </div>
        <button type="button" className="button ghost no-print" onClick={() => window.print()}>
          Print or save as PDF
        </button>
      </div>
      <section className="stack tight">
        <ScoreBar gaps={journey.gaps} />
        <Key gaps={journey.gaps} />
        <p>
          {change > 0 && `Up from ${first}% at the first check.`}
          {change < 0 && `Down from ${first}% at the first check.`}
          {change === 0 && "No change since the first check."}
        </p>
      </section>
      <div className="columns">
        <section className="stack">
          <h2>{plural(report.acquired.length, "skill")} proven in code</h2>
          <ul className="list rows">
            {report.acquired.map((s) => (
              <li key={s.id}>
                <h3>{s.name}</h3>
                {proofs(s)[0] && <FileLink evidence={proofs(s)[0]} />}
              </li>
            ))}
          </ul>
          {report.in_progress.length > 0 && (
            <>
              <h2>In progress</h2>
              <ul className="list rows">
                {report.in_progress.map((o) => (
                  <li key={o.id}>
                    <h3>{o.goal}</h3>
                    <span>{o.skill}</span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
        <div className="stack side loose">
          <section className="stack">
            <h2>Do next</h2>
            <ol className="next">
              {report.next_steps.map((step) => (
                <li key={step}>{step.replace(" h)", "\u00a0h)")}</li>
              ))}
            </ol>
          </section>
          {report.remaining_gaps.length > 0 && (
            <section className="stack">
              <h2>Still to prove</h2>
              <ul className="list rows">
                {report.remaining_gaps.map((g) => {
                  const skill = journey.skills.find((s) => s.id === g.skill_id);
                  return (
                    <li key={g.skill_id}>
                      <h3>{g.skill}</h3>
                      {skill && <Chip status={skill.status} />}
                    </li>
                  );
                })}
              </ul>
            </section>
          )}
          {struggling.length > 0 && (
            <section className="stack">
              <h2>Needs practice</h2>
              <ul className="list rows">
                {struggling.map(([name, concepts]) => (
                  <li key={name}>
                    <h3>{name}</h3>
                    <span>{concepts.join(", ")}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      </div>
    </>
  );
}
