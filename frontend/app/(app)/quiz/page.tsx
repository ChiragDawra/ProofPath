"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Icon, Problem, Working } from "@/components/ui";
import { api, session, toApiError, type ApiError } from "@/lib/api";
import { goals } from "@/lib/format";
import { useJourney } from "@/lib/journey";
import type { GradedAnswer, GradeResponse, Question, Quiz, SubmittedAnswer } from "@/lib/types";

type Answers = Record<string, { option?: number; code?: string }>;

/** An open quiz survives a reload, so no AI call is spent on writing it twice. */
const saved = {
  key: (goal: string) => `quiz:${goal}`,
  get(goal: string): Quiz | null {
    const text = sessionStorage.getItem(this.key(goal));
    return text ? JSON.parse(text) : null;
  },
  set(goal: string, quiz: Quiz) {
    sessionStorage.setItem(this.key(goal), JSON.stringify(quiz));
  },
  clear(goal: string) {
    sessionStorage.removeItem(this.key(goal));
  },
};

async function firstAnswers(quiz: Quiz): Promise<Answers> {
  if (session.isExample()) return (await import("@/lib/example")).savedAnswers();
  return Object.fromEntries(
    quiz.questions.flatMap((q) => (q.type === "code" ? [[q.id, { code: q.starter }]] : [])),
  );
}

function QuizScreen() {
  const id = useSearchParams().get("goal") ?? "";
  const { journey, refresh } = useJourney();
  const goal = goals(journey?.plan).find((o) => o.id === id);
  const [quiz, setQuiz] = useState<Quiz | null>(null);
  const [answers, setAnswers] = useState<Answers>({});
  const [graded, setGraded] = useState<GradeResponse | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [missing, setMissing] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const loading = useRef(false);

  const load = useCallback(async () => {
    if (loading.current) return;
    loading.current = true;
    setError(null);
    setGraded(null);
    setMissing([]);
    setQuiz(null);
    try {
      const next = saved.get(id) ?? (await api.quiz(id));
      saved.set(id, next);
      setAnswers(await firstAnswers(next));
      setQuiz(next);
    } catch (e) {
      setError(toApiError(e));
    }
    loading.current = false;
  }, [id, setAnswers]);

  const known = Boolean(goal);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- asks the server for a quiz
    if (known) void load();
  }, [known, load]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!quiz) return;
    const open = quiz.questions.flatMap((q, i) =>
      q.type === "mcq" && answers[q.id]?.option === undefined ? [i + 1] : [],
    );
    setMissing(open);
    if (open.length) return;
    setBusy(true);
    setError(null);
    try {
      const sent: SubmittedAnswer[] = quiz.questions.map((q) => ({
        question_id: q.id,
        ...answers[q.id],
      }));
      const result = await api.grade(quiz.id, sent);
      saved.clear(id);
      await refresh();
      setGraded(result);
      window.scrollTo({ top: 0 });
    } catch (e) {
      const problem = toApiError(e);
      if (problem.code === "quiz_already_graded" || problem.code === "quiz_not_found")
        saved.clear(id);
      setError(problem);
    }
    setBusy(false);
  }

  if (!goal)
    return (
      <div className="thin stack">
        <h1>This goal is not in your plan</h1>
        <p>
          <Link href="/plan">Back to the plan</Link>
        </p>
      </div>
    );

  if (graded && quiz)
    return <Result quiz={quiz} graded={graded} answers={answers} goal={goal.id} again={load} />;

  const effect =
    goal.kind === "learn" && goal.done_by === "quiz"
      ? "Get all five right to finish this goal."
      : goal.kind === "review"
        ? "Get these concepts right to finish the review."
        : "This goal is finished by a push. The quiz shows what to go over first.";
  return (
    <div className="thin">
      <div className="title">
        <div>
          <h1>{goal.skill} quiz</h1>
          <p>
            {goal.goal.replace(/\.$/, "")}. {effect} It does not change your score.
          </p>
        </div>
      </div>
      {error && !quiz && <Problem error={error} retry={load} />}
      {!quiz && !error && <Working>Writing five questions. This takes about 10 seconds.</Working>}
      {quiz && (
        <form className="quiz" onSubmit={submit}>
          {session.isExample() && (
            <p className="notice">The example person&apos;s answers are filled in and cannot be changed.</p>
          )}
          {quiz.questions.map((q, i) => (
            <fieldset key={q.id} disabled={busy || session.isExample()}>
              <Prompt question={q} number={i + 1} />
              {q.type === "mcq" ? (
                q.options.map((option, n) => (
                  <label key={option} className="option">
                    <input
                      type="radio"
                      name={q.id}
                      checked={answers[q.id]?.option === n}
                      onChange={() => setAnswers((a) => ({ ...a, [q.id]: { option: n } }))}
                    />
                    <span>{option}</span>
                  </label>
                ))
              ) : (
                <textarea
                  className="editor"
                  aria-label="Your code"
                  rows={9}
                  maxLength={5000}
                  spellCheck={false}
                  autoCapitalize="none"
                  value={answers[q.id]?.code ?? ""}
                  onChange={(e) => {
                    const code = e.target.value;
                    setAnswers((a) => ({ ...a, [q.id]: { code } }));
                  }}
                />
              )}
            </fieldset>
          ))}
          {missing.length > 0 && (
            <p className="problem" role="alert">
              Still to answer: {missing.length === 1 ? "question" : "questions"}{" "}
              {new Intl.ListFormat("en-GB").format(missing.map(String))}.
            </p>
          )}
          {error && (
            <Problem error={error} />
          )}
          <div className="row">
            <button className="button" disabled={busy}>
              {busy ? "Checking your answers" : "Check my answers"}
            </button>
            <Link className="button ghost" href="/plan">
              Back to the plan
            </Link>
          </div>
        </form>
      )}
    </div>
  );
}

function Prompt({ question, number }: { question: Question; number: number }) {
  return (
    <legend>
      <span>
        Question {number} of 5, {question.concept}
      </span>
      {question.prompt}
    </legend>
  );
}

function Result({
  quiz,
  graded,
  answers,
  goal,
  again,
}: {
  quiz: Quiz;
  graded: GradeResponse;
  answers: Answers;
  goal: string;
  again: () => void;
}) {
  const { result, plan_changes } = graded;
  const marks = new Map(result.answers.map((a) => [a.question_id, a]));
  const items = quiz.questions.map((q, i) => ({ q, number: i + 1, mark: marks.get(q.id)! }));
  const wrong = items.filter((x) => !x.mark.correct);
  const right = items.filter((x) => x.mark.correct);
  const topics = [...new Set(wrong.map((x) => x.q.concept))];
  return (
    <div className="thin">
      <h1>
        {result.score} of {result.total} right.{" "}
        {topics.length
          ? `${new Intl.ListFormat("en-GB").format(topics)} ${topics.length === 1 ? "needs" : "need"} another look.`
          : "No mistakes."}
      </h1>
      <section className="change stack tight">
        <h2>{plan_changes.length ? "Your plan changed" : "Your plan stays the same"}</h2>
        {plan_changes.map((change) => (
          <p key={change}>{change}</p>
        ))}
        {!plan_changes.length && (
          <p>
            {wrong.length
              ? "These concepts already have a review in your plan."
              : "This goal is finished by a push, so build it next."}
          </p>
        )}
      </section>
      {wrong.length > 0 && (
        <div className="quiz">
          {wrong.map(({ q, number, mark }) => (
            <fieldset key={q.id}>
              <Prompt question={q} number={number} />
              {q.type === "mcq" ? (
                q.options.map((option, n) => (
                  <Marked key={option} text={option} index={n} mark={mark} chosen={answers[q.id]?.option} />
                ))
              ) : (
                <pre className="editor">{answers[q.id]?.code || "No answer"}</pre>
              )}
              <p>{mark.explanation}</p>
            </fieldset>
          ))}
        </div>
      )}
      {right.length > 0 && (
        <section className="stack">
          <h2>You got {wrong.length ? "these" : "all of these"} right</h2>
          <ul className="list">
            {right.map(({ q, number, mark }) => (
              <li key={q.id} className="ok">
                <Icon name="check" />
                <div>
                  <h3>
                    Question {number}, {q.concept}
                  </h3>
                  <p>{mark.explanation}</p>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}
      <div className="row">
        <Link className="button" href={`/plan#${goal}`}>
          See my plan
        </Link>
        {!session.isExample() && (
          <button type="button" className="button ghost" onClick={again}>
            Try a new quiz
          </button>
        )}
      </div>
    </div>
  );
}

function Marked({
  text,
  index,
  mark,
  chosen,
}: {
  text: string;
  index: number;
  mark: GradedAnswer;
  chosen?: number;
}) {
  const look = index === mark.correct_option ? "right" : index === chosen ? "wrong" : "";
  return (
    <div className={`option ${look}`}>
      <span>{text}</span>
      {look && <strong>{look === "right" ? "Right answer" : "Your answer"}</strong>}
    </div>
  );
}

export default function Page() {
  return (
    <Suspense>
      <QuizScreen />
    </Suspense>
  );
}
