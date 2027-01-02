"use client";

import Link from "next/link";
import { Rescan } from "@/components/news";
import { Score } from "@/components/score";
import { Chip, Proof } from "@/components/ui";
import { session } from "@/lib/api";
import { moment, proofs, refused } from "@/lib/format";
import { useJourney } from "@/lib/journey";
import type { Skill } from "@/lib/types";

export default function SkillMap() {
  const { journey } = useJourney();
  if (!journey?.gaps) return null;
  const { skills, gaps } = journey;
  const proven = skills.filter((s) => s.status === "proven" && s.in_target_role);
  const extra = skills.filter((s) => s.status === "proven" && !s.in_target_role);
  const claimed = skills.filter((s) => s.status === "claimed" && !s.in_target_role);

  return (
    <>
      <section className="stack">
        <div className="title">
          <div>
            <h1>You are {gaps.readiness}% ready for this job</h1>
            <p>
              {journey.role_title}.
              {journey.last_scanned_at && ` GitHub last checked ${moment(journey.last_scanned_at)}.`}
            </p>
          </div>
          <Rescan />
        </div>
        <Score gaps={gaps} />
      </section>

      <div className="columns">
        <section className="stack">
          <h2>Proven by your code</h2>
          {proven.length ? (
            <div className="grid">
              {proven.map((s) => (
                <ProvenSkill key={s.id} skill={s} />
              ))}
            </div>
          ) : (
            <p className="empty">
              Nothing this job asks for is proven yet. <Link href="/plan">Your plan</Link> starts
              with what to build first.
            </p>
          )}
        </section>

        <section className="stack side">
          <h2>Still to prove</h2>
          {gaps.gaps.length ? (
            <ul className="list">
              {gaps.gaps.map((g) => {
                const skill = skills.find((s) => s.id === g.skill_id);
                return (
                  <li key={g.skill_id} id={`skill-${g.skill_id}`}>
                    <div className="line">
                      <h3>{g.skill}</h3>
                      <span>+{g.points_available} points</span>
                      {skill && <Chip status={skill.status} />}
                    </div>
                    <p>{g.reason}</p>
                    {skill && <Struggles skill={skill} />}
                    {skill && <Refused skill={skill} />}
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="empty">Your code proves every skill this job asks for.</p>
          )}
          <p className="hint">
            Work in private or employer repos is invisible to us, so those skills stay Claimed.
          </p>
        </section>
      </div>

      {(extra.length > 0 || claimed.length > 0) && (
        <details className="more">
          <summary>Skills this job does not ask for ({extra.length + claimed.length})</summary>
          <div className="grid">
            {extra.map((s) => (
              <ProvenSkill key={s.id} skill={s} />
            ))}
          </div>
          {claimed.length > 0 && (
            <ul className="list">
              {claimed.map((s) => (
                <li key={s.id}>
                  <div className="line">
                    <h3>{s.name}</h3>
                    <Chip status={s.status} />
                  </div>
                  <Refused skill={s} />
                </li>
              ))}
            </ul>
          )}
        </details>
      )}

      {!session.isExample() && (
        <p className="hint">
          Changed something the quick check missed?{" "}
          <Link href="/building?again">Check every repo again</Link>. It takes about 30 seconds.
        </p>
      )}
    </>
  );
}

function ProvenSkill({ skill }: { skill: Skill }) {
  const [first, ...rest] = proofs(skill);
  if (!first) return null; // never show Proven without its proof
  return (
    <article className="card skill" id={`skill-${skill.id}`}>
      <div className="line">
        <h3>{skill.name}</h3>
        <Chip status="proven" />
      </div>
      <Proof evidence={first} />
      <Struggles skill={skill} />
      {rest.length > 0 && (
        <details>
          <summary>{rest.length} more</summary>
          {rest.map((e) => (
            <Proof key={e.id} evidence={e} />
          ))}
        </details>
      )}
    </article>
  );
}

function Struggles({ skill }: { skill: Skill }) {
  if (!skill.struggling_concepts?.length) return null;
  return <p className="struggle">Struggling with: {skill.struggling_concepts.join(", ")}</p>;
}

function Refused({ skill }: { skill: Skill }) {
  const found = refused(skill);
  if (!found.length) return null;
  return (
    <details>
      <summary>
        {found.length === 1 ? "1 file that does not count" : `${found.length} files that do not count`}
      </summary>
      {found.map((e) => (
        <div key={e.id} className="stack tight">
          <Proof evidence={e} />
          <p>
            <strong>Does not count:</strong> {e.rejected_reason}
          </p>
        </div>
      ))}
    </details>
  );
}
