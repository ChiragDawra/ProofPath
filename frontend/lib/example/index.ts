/**
 * The example profile: an invented person whose journey runs in the browser, with no API call.
 * The data is copied from contracts/mocks/, which the real backend code writes (npm run contract).
 */
import { ApiError } from "../api";
import { goals, moment, plural, proofs } from "../format";
import type {
  ChatAnswer, GapResult, GradeResponse, Journey, Plan, ProfileResult, Quiz, Report, RescanResult,
} from "../types";
import gapsFile from "./gaps.json";
import gradeFile from "./grade.json";
import journeyFile from "./journey.json";
import planFile from "./plan.json";
import profileFile from "./profile.json";
import quizFile from "./quiz.json";
import rescanFile from "./rescan.json";

const after = journeyFile as Journey;
const before = {
  skills: (profileFile as ProfileResult).skills,
  gaps: gapsFile as GapResult,
  plan: planFile as Plan,
};
const quiz = quizFile as Quiz;
const grade = gradeFile as GradeResponse;
const rescan = rescanFile as unknown as RescanResult;

const KEY = "example-progress";
type Done = { quiz?: boolean; push?: boolean };
const progress = (): Done => JSON.parse(sessionStorage.getItem(KEY) ?? "{}");
const mark = (step: keyof Done) =>
  sessionStorage.setItem(KEY, JSON.stringify({ ...progress(), [step]: true }));
const pause = (ms: number) => new Promise((done) => setTimeout(done, ms));

const withoutReview = (plan: Plan): Plan => ({
  ...plan,
  weeks: plan.weeks.map((w) => {
    const reviews = w.objectives.filter((o) => o.kind === "review");
    return {
      ...w,
      hours: w.hours - reviews.reduce((sum, o) => sum + o.hours, 0),
      objectives: w.objectives.filter((o) => o.kind !== "review"),
    };
  }),
});

function journey(): Journey {
  const done = progress();
  const at = done.push ? { skills: after.skills, gaps: after.gaps, plan: after.plan! } : before;
  const struggling = new Map(
    done.quiz ? after.skills.map((s) => [s.id, s.struggling_concepts] as const) : [],
  );
  return {
    ...after,
    gaps: at.gaps,
    skills: at.skills.map((s) => ({ ...s, struggling_concepts: struggling.get(s.id) ?? [] })),
    plan: done.quiz ? (done.push ? at.plan : grade.plan) : withoutReview(at.plan),
  };
}

function report(): Report {
  const now = journey();
  const first = { at: now.created_at, readiness: before.gaps.readiness };
  const open = goals(now.plan).filter((o) => o.status !== "done");
  return {
    based_on: `3 public repos, checked ${moment(now.last_scanned_at!)}`,
    readiness: now.gaps!.readiness,
    history: progress().push ? [first, { at: first.at, readiness: after.gaps!.readiness }] : [first],
    acquired: now.skills.filter((s) => s.status === "proven"),
    in_progress: open.filter((o) => o.status === "in_progress"),
    remaining_gaps: now.gaps!.gaps,
    struggling: Object.fromEntries(
      now.skills.flatMap((s) =>
        s.struggling_concepts?.length ? [[s.name, s.struggling_concepts]] : [],
      ),
    ),
    next_steps: [
      ...open.slice(0, 3).map((o) => `${o.goal} (${o.hours} h)`),
      "Push your work, then check your progress to update the score.",
    ],
  };
}

function check(): RescanResult {
  if (progress().push) {
    const readiness = after.gaps!.readiness;
    return {
      ...rescan,
      repos_changed: 0,
      readiness_before: readiness,
      readiness_after: readiness,
      flips: [],
      objectives_completed: [],
    };
  }
  mark("push");
  return rescan;
}

function chat(message: string): ChatAnswer {
  const now = journey();
  const gap = now.gaps!.gaps[0];
  const skill = now.skills.find((s) => s.id === gap.skill_id)!;
  const week = now.plan!.weeks.find((w) => w.objectives.some((o) => o.status !== "done"))!;
  const next = week.objectives.find((o) => o.status !== "done")!;
  const gapSource = {
    id: gap.skill_id, kind: "skill" as const, label: `${gap.skill}: ${skill.status}`, url: null,
  };
  const goalSource = {
    id: next.id, kind: "objective" as const, label: `Week ${week.number}: ${next.goal}`, url: null,
  };
  if (message.startsWith("Am I ready")) {
    const proven = now.skills.filter((s) => s.status === "proven");
    const proof = proofs(proven[0])[0];
    return {
      answer:
        `Not yet. Your readiness is ${now.gaps!.readiness}%. Your code proves ${proven.length} of ` +
        `${now.skills.length} skills, for example ${proven[0].name} [1]. ` +
        `Your biggest gap is ${gap.skill} [2].`,
      citations: [{ id: proof.id, kind: "evidence", label: proof.label, url: proof.url }, gapSource],
    };
  }
  if (message.startsWith("What should I do"))
    return {
      answer: `Start with "${next.goal}" [1]. It takes about ${plural(next.hours, "hour")}.`,
      citations: [goalSource],
    };
  return { answer: `${gap.skill} is ${skill.status} [1]. ${gap.reason}`, citations: [gapSource] };
}

/** The invented person misses both questions on Services. */
export function savedAnswers() {
  return Object.fromEntries(
    grade.result.answers.map((a) => {
      const question = quiz.questions.find((q) => q.id === a.question_id)!;
      if (question.type === "code") return [a.question_id, { code: SOLUTION }];
      const right = a.correct_option!;
      const option = a.correct ? right : (right + 1) % question.options.length;
      return [a.question_id, { option }];
    }),
  );
}

const SOLUTION = `rules:
  - host: shop.example.com
    http:
      paths:
        - path: /api
          pathType: Prefix
          backend:
            service:
              name: shop-api
              port:
                number: 80
`;

/** Skills whose goals have a quiz in the example. */
export const hasQuiz = (skillId: string) => skillId === quiz.skill_id;

export async function answerExample<T>(method: string, path: string, body?: unknown): Promise<T> {
  const give = (value: unknown) => value as T;
  if (path === "/journeys/current") return give(method === "DELETE" ? undefined : journey());
  if (path === "/journeys/current/report") return give(report());
  await pause(900); // long enough to see that something is happening
  if (path === "/agent/rescan") return give(check());
  if (path === "/agent/chat") return give(chat((body as { message: string }).message));
  if (path === "/agent/quiz")
    return give({ ...quiz, objective_id: (body as { objective_id: string }).objective_id });
  if (path.endsWith("/grade")) {
    mark("quiz");
    return give(grade);
  }
  throw new ApiError("example", "The example profile cannot do this.", false);
}
