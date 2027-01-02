"use client";

import Link from "next/link";
import { Rescan } from "@/components/news";
import { Icon } from "@/components/ui";
import { session } from "@/lib/api";
import { hasQuiz } from "@/lib/example";
import { day, goals, plural, shortDay } from "@/lib/format";
import { useJourney } from "@/lib/journey";
import type { Objective, Week } from "@/lib/types";

export default function PlanPage() {
  const { journey } = useJourney();
  const plan = journey?.plan;
  if (!journey || !plan) return null;
  const last = plan.weeks.findLastIndex((w) => w.objectives.length > 0);
  const busy = plan.weeks.slice(0, last + 1);
  const free = plan.weeks.slice(last + 1);

  return (
    <>
      <div className="title">
        <div>
          <h1>Your plan to {day(journey.deadline)}</h1>
          <p>
            {plural(plan.hours_per_week, "hour")} a week. Skills your code already proved are left
            out.
          </p>
        </div>
        <Rescan />
      </div>
      {goals(plan).length === 0 ? (
        <p className="empty">Nothing to plan. Your code proves every skill this job asks for.</p>
      ) : (
        <Strip weeks={plan.weeks} last={last} />
      )}
      <div className="weeks">
        {busy.map((w) => (
          <WeekRow key={w.number} week={w} />
        ))}
        {free.length > 0 && busy.length > 0 && (
          <p className="free">
            {free.length === 1
              ? `Week ${free[0].number} is free.`
              : `Weeks ${free[0].number} to ${free.at(-1)!.number} are free.`}
          </p>
        )}
      </div>
      {plan.unscheduled.length > 0 && (
        <section className="stack">
          <h2>Does not fit before {day(journey.deadline)}</h2>
          <ul className="list rows">
            {plan.unscheduled.map((u) => (
              <li key={u.skill_id}>
                <h3>{u.skill}</h3>
                <span>{plural(u.hours, "hour")}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}

/** All weeks up to the deadline at a glance. Each block is one goal, as tall as its hours. */
function Strip({ weeks, last }: { weeks: Week[]; last: number }) {
  return (
    <nav className="strip" aria-label="Weeks">
      {weeks.map((w, i) => {
        const room = Math.max(w.capacity, w.objectives.reduce((sum, o) => sum + o.hours, 0));
        const load = w.hours ? `${w.hours} h` : w.objectives.length ? "Done" : "Free";
        const column = (
          <>
            <span className="tower" aria-hidden="true">
              {w.objectives.map((o) => (
                <span key={o.id} className={o.status} style={{ height: `${(o.hours / room) * 100}%` }} />
              ))}
            </span>
            <span className="hidden">Week {w.number},</span>
            <strong>{load}</strong>
            <span>{shortDay(w.starts_on)}</span>
          </>
        );
        return i <= last ? (
          <a key={w.number} href={`#week-${w.number}`}>
            {column}
          </a>
        ) : (
          <div key={w.number}>{column}</div>
        );
      })}
    </nav>
  );
}

function WeekRow({ week }: { week: Week }) {
  // The API counts open work only, so a finished week would read "0 of 10 h"
  const finished = week.objectives.length > 0 && week.objectives.every((o) => o.status === "done");
  return (
    <section className="week" id={`week-${week.number}`}>
      <div className="when">
        <h2>Week {week.number}</h2>
        <p>From {day(week.starts_on)}</p>
        <p>{finished ? "All done" : `${week.hours} of ${week.capacity} h`}</p>
      </div>
      <div className="goals">
        {week.objectives.length ? (
          week.objectives.map((o) => <Goal key={o.id} goal={o} />)
        ) : (
          <p className="free">Free</p>
        )}
      </div>
    </section>
  );
}

function Goal({ goal }: { goal: Objective }) {
  const done = goal.status === "done";
  const task = goal.build_task;
  return (
    <article className={`goal ${goal.status}`} id={goal.id}>
      <span className="dot">{done && <Icon name="check" size={12} />}</span>
      <div>
        <h3>{goal.goal}</h3>
        {done ? (
          <p>
            {goal.done_by === "push" ? "Done. Your push proved it." : "Done. You got every quiz answer right."}
          </p>
        ) : (
          <>
            {task && (
              <p className="task">
                <strong>
                  {goal.done_by === "push" ? "Build" : "Practise"} in {task.repo ?? "a new repo"}:
                </strong>{" "}
                {task.task}
              </p>
            )}
            {goal.resources.length > 0 && (
              <ul className="links">
                {goal.resources.map((r) => (
                  <li key={r.url}>
                    <a href={r.url} target="_blank" rel="noreferrer">
                      {r.title}
                    </a>
                  </li>
                ))}
              </ul>
            )}
            <p className="finish">
              <Icon name={goal.done_by === "push" ? "push" : "pen"} size={15} />
              <span>
                {goal.status === "in_progress" && "Started. "}
                <How goal={goal} />
              </span>
            </p>
          </>
        )}
      </div>
      <div className="meta">
        <span>
          {goal.skill}, {goal.hours} h
        </span>
        {!done && (!session.isExample() || hasQuiz(goal.skill_id)) && (
          <Link className="button ghost small" href={`/quiz?goal=${encodeURIComponent(goal.id)}`}>
            Take the quiz
          </Link>
        )}
      </div>
    </article>
  );
}

function How({ goal }: { goal: Objective }) {
  if (goal.kind === "review") return "Finished when you get these concepts right in a quiz.";
  if (goal.done_by === "quiz") return "Finished by a quiz with no mistakes.";
  return <>Finished by a push. Counts when: {goal.build_task?.proves_when}</>;
}
