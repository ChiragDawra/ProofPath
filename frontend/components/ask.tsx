"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, session, toApiError, type ApiError } from "@/lib/api";
import { useJourney } from "@/lib/journey";
import type { ChatAnswer } from "@/lib/types";
import { Icon, Problem, Working } from "./ui";

type Turn = { question: string; answer?: ChatAnswer; error?: ApiError };

export function Ask({ open, close }: { open: boolean; close: () => void }) {
  const { journey } = useJourney();
  const dialog = useRef<HTMLDialogElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const example = session.isExample();

  useEffect(() => {
    if (open) dialog.current?.showModal();
    else dialog.current?.close();
  }, [open]);
  useEffect(() => {
    // Braces matter: in new browsers this returns a promise, which an effect must not return.
    if (turns.length) void end.current?.scrollIntoView({ block: "nearest" });
  }, [turns]);

  const gap = journey?.gaps?.gaps[0]?.skill;
  const ideas = [
    "Am I ready to apply?",
    "What should I do this week?",
    ...(gap ? [`Why is ${gap} not proven?`] : []),
  ];

  async function ask(question: string) {
    if (busy || !question.trim()) return;
    setBusy(true);
    setText("");
    setTurns((t) => [...t.filter((x) => !x.error), { question }]);
    let result: Partial<Turn>;
    try {
      result = { answer: await api.chat(question) };
    } catch (e) {
      result = { error: toApiError(e) };
    }
    setTurns((t) => [...t.slice(0, -1), { question, ...result }]);
    setBusy(false);
  }

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void ask(text);
  };

  return (
    <dialog
      ref={dialog}
      className="ask"
      aria-labelledby="ask-title"
      onClose={close}
      onClick={(e) => e.target === dialog.current && close()}
    >
      <div className="ask-in">
        <div className="ask-top">
          <h2 id="ask-title">Ask ProofPath</h2>
          <button type="button" className="close" onClick={close} aria-label="Close">
            <Icon name="close" size={18} />
          </button>
        </div>
        <div className="talk" aria-live="polite">
          {turns.map((t, i) => (
            <div key={i} className="turn">
              <p className="me">{t.question}</p>
              {t.answer && <Answer answer={t.answer} turn={i} close={close} />}
              {t.error && <Problem error={t.error} retry={() => ask(t.question)} />}
              {!t.answer && !t.error && <Working>Looking through your results</Working>}
            </div>
          ))}
          <div ref={end} />
        </div>
        <div className="ideas">
          {ideas
            .filter((q) => !turns.some((t) => t.question === q))
            .map((q) => (
              <button key={q} type="button" className="idea" onClick={() => ask(q)} disabled={busy}>
                {q}
              </button>
            ))}
        </div>
        {example ? (
          <p className="hint">The example answers only these questions.</p>
        ) : (
          <form onSubmit={submit}>
            <label htmlFor="question">Your question</label>
            <div className="row tight">
              <input
                id="question"
                value={text}
                onChange={(e) => setText(e.target.value)}
                maxLength={1000}
                autoComplete="off"
              />
              <button className="button" disabled={busy || !text.trim()}>
                Ask
              </button>
            </div>
            <p className="hint">
              Answers use only your own results. Questions go to Google Gemini or Groq.
            </p>
          </form>
        )}
      </div>
    </dialog>
  );
}

function Answer({ answer, turn, close }: { answer: ChatAnswer; turn: number; close: () => void }) {
  const parts = answer.answer.split(/(\[\d+\])/);
  return (
    <div className="answer">
      <p>
        {parts.map((part, i) => {
          const n = Number(part.match(/^\[(\d+)\]$/)?.[1]);
          if (!n || !answer.citations[n - 1]) return part;
          return (
            <a key={i} className="cite" href={`#source-${turn}-${n}`} aria-label={`Source ${n}`}>
              {n}
            </a>
          );
        })}
      </p>
      {answer.citations.length > 0 && (
        <ol>
          {answer.citations.map((c, i) => (
            <li key={c.id} id={`source-${turn}-${i + 1}`}>
              <span>{i + 1}</span>
              {c.url?.startsWith("https://github.com/") && !session.isExample() ? (
                <a href={c.url} target="_blank" rel="noreferrer">
                  {c.label}
                </a>
              ) : c.kind === "evidence" ? (
                c.label
              ) : (
                <Link
                  href={c.kind === "objective" ? `/plan#${c.id}` : `/map#skill-${c.id}`}
                  onClick={close}
                >
                  {c.label}
                </Link>
              )}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
