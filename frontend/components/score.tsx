"use client";

import type { GapResult } from "@/lib/types";
import { Chip } from "./ui";

const ORDER = ["proven", "claimed", "missing"] as const;

/**
 * One block per skill the job asks for. Width is how much it matters, fill is how much is proven.
 * Hidden from screen readers: the lists and the table around it say the same in words.
 */
export function ScoreBar({ gaps }: { gaps: GapResult }) {
  const lines = [...gaps.breakdown].sort(
    (a, b) =>
      ORDER.indexOf(a.status) - ORDER.indexOf(b.status) ||
      b.points - a.points ||
      b.weight - a.weight,
  );
  return (
    <span className="bar" aria-hidden="true">
      {lines.map((l) => (
        <span
          key={l.skill_id}
          className={`block ${l.status}`}
          style={{ flexGrow: l.weight }}
          title={`${l.skill}: ${l.status}`}
        >
          <span className="fill" style={{ width: `${l.credit * 100}%` }} />
          <span className="name">{l.skill}</span>
        </span>
      ))}
    </span>
  );
}

export function Key({ gaps }: { gaps: GapResult }) {
  return (
    <ul className="key">
      {ORDER.map((status) => (
        <li key={status} className={status}>
          {gaps.breakdown.filter((l) => l.status === status).length} {status}
        </li>
      ))}
      <li>Wider blocks matter more to this job.</li>
    </ul>
  );
}

export function Score({ gaps }: { gaps: GapResult }) {
  const points = gaps.breakdown.reduce((sum, l) => sum + l.points, 0);
  const weight = gaps.breakdown.reduce((sum, l) => sum + l.weight, 0);
  return (
    <div className="score">
      <ScoreBar gaps={gaps} />
      <Key gaps={gaps} />
      <details>
        <summary>How the score is worked out</summary>
        <p>
          Points are weight times credit. The score is all points divided by all weight:{" "}
          {points.toFixed(2)} of {weight}, or {gaps.readiness}%. Quizzes never change it.
        </p>
        <div className="scroll" role="region" aria-label="Score by skill" tabIndex={0}>
          <table>
            <thead>
              <tr>
                <th scope="col">Skill</th>
                <th scope="col">In the job post</th>
                <th scope="col">Status</th>
                <th scope="col" className="num">Weight</th>
                <th scope="col" className="num">Credit</th>
                <th scope="col" className="num">Points</th>
              </tr>
            </thead>
            <tbody>
              {gaps.breakdown.map((l) => (
                <tr key={l.skill_id}>
                  <th scope="row">{l.skill}</th>
                  <td>
                    {l.level === "required" ? "Required" : "Preferred"}, {l.mentions}x
                  </td>
                  <td>
                    <Chip status={l.status} />
                  </td>
                  <td className="num">{l.weight}</td>
                  <td className="num">{l.credit.toFixed(2)}</td>
                  <td className="num">{l.points.toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <th scope="row">Total</th>
                <td />
                <td />
                <td className="num">{weight}</td>
                <td />
                <td className="num">{points.toFixed(2)}</td>
              </tr>
            </tfoot>
          </table>
        </div>
      </details>
    </div>
  );
}
