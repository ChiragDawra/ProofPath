"use client";

import { useRef } from "react";
import type { GapResult } from "@/lib/types";
import { Chip } from "./ui";

/** One block per skill the job asks for. Width is how much it matters, fill is how much is proven. */
export function ScoreBar({ gaps, tall }: { gaps: GapResult; tall?: boolean }) {
  const lines = [...gaps.breakdown].sort((a, b) => b.points - a.points || b.weight - a.weight);
  return (
    <span className={tall ? "bar tall" : "bar"}>
      {lines.map((l) => (
        <span
          key={l.skill_id}
          className={`block ${l.status}`}
          style={{ flexGrow: l.weight }}
          title={`${l.skill}: ${l.status}`}
        >
          <span style={{ width: `${l.credit * 100}%` }} />
        </span>
      ))}
    </span>
  );
}

export function Score({ gaps }: { gaps: GapResult }) {
  const details = useRef<HTMLDetailsElement>(null);
  const points = gaps.breakdown.reduce((sum, l) => sum + l.points, 0);
  const weight = gaps.breakdown.reduce((sum, l) => sum + l.weight, 0);
  const toggle = () => {
    if (details.current) details.current.open = !details.current.open;
  };
  return (
    <div className="score">
      <button
        type="button"
        className="bar-button"
        onClick={toggle}
        aria-label={`Readiness ${gaps.readiness}%. Show how the score is worked out.`}
      >
        <ScoreBar gaps={gaps} tall />
      </button>
      <p className="hint">Each block is a skill the job asks for. Wider means it matters more.</p>
      <details ref={details}>
        <summary>How the score is worked out</summary>
        <p>
          Points are weight times credit. The score is all points divided by all weight:{" "}
          {points.toFixed(2)} of {weight}, or {gaps.readiness}%. Quizzes never change it.
        </p>
        <div className="scroll">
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
