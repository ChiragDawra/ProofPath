"use client";

import { session, type ApiError } from "@/lib/api";
import { lineNumber, path } from "@/lib/format";
import type { Evidence, Status } from "@/lib/types";

const PATHS = {
  check: "M3 8.5 6.5 12 13 4.5",
  quote: "M3 4h10M3 8h10M3 12h6",
  ring: "M8 2.5a5.5 5.5 0 1 1 0 11a5.5 5.5 0 0 1 0-11",
  arrow: "M3 8h10M9 4l4 4-4 4",
  out: "M6 3H3v10h10v-3M9 3h4v4M13 3 7.5 8.5",
  again: "M13.5 8a5.5 5.5 0 1 1-1.6-3.9M13.5 2v3h-3",
  push: "M8 13V3.5M4 7l4-4 4 4",
  pen: "M3 13l.6-2.8L10.8 3 13 5.2 5.8 12.4z",
  close: "M3.5 3.5l9 9M12.5 3.5l-9 9",
};

export function Icon({ name, size = 16 }: { name: keyof typeof PATHS; size?: number }) {
  return (
    <svg
      aria-hidden="true"
      width={size}
      height={size}
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth={name === "check" ? 2.3 : 1.8}
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={PATHS[name]} />
    </svg>
  );
}

export function Logo() {
  return (
    <span className="logo">
      <svg aria-hidden="true" width="26" height="26" viewBox="0 0 28 28">
        <rect width="28" height="28" rx="5" />
        <path
          d="M6 19.5h5l3-5 2.5 3L22 8.5"
          fill="none"
          strokeWidth="2.6"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
      ProofPath
    </span>
  );
}

const CHIP = {
  proven: { icon: "check", text: "Proven" },
  claimed: { icon: "quote", text: "Claimed" },
  missing: { icon: "ring", text: "Missing" },
} as const;

export function Chip({ status }: { status: Status }) {
  const { icon, text } = CHIP[status];
  return (
    <span className={`chip ${status}`}>
      <Icon name={icon} size={12} />
      {text}
    </span>
  );
}

export function CodeLine({ number, text, dark }: { number: string; text: string; dark?: boolean }) {
  return (
    <div className={dark ? "code dark" : "code"}>
      {number && <span className="n">{number}</span>}
      <span className="text">{text}</span>
    </div>
  );
}

/** The deep colour field on the left of the start and progress pages. */
export function Field({ title, lead, children }: { title: string; lead: string; children?: React.ReactNode }) {
  return (
    <section className="field">
      <Logo />
      <div>
        <h1 className="huge">{title}</h1>
        <p className="lead">{lead}</p>
      </div>
      {children}
    </section>
  );
}

/** Opens the exact file and line. The example person's repos are invented, so theirs is plain text. */
export function FileLink({ evidence, light }: { evidence: Evidence; light?: boolean }) {
  const real = evidence.url?.startsWith("https://github.com/") && !session.isExample();
  const className = light ? "file light" : "file";
  if (!real) return <span className={className}>{path(evidence)}</span>;
  return (
    <a className={className} href={evidence.url!} target="_blank" rel="noreferrer">
      {path(evidence)}
      <Icon name="out" size={13} />
      <span className="hidden">, opens on GitHub</span>
    </a>
  );
}

export function Proof({ evidence, dark }: { evidence: Evidence; dark?: boolean }) {
  return (
    <div className="proof">
      <CodeLine number={lineNumber(evidence)} text={evidence.quote} dark={dark} />
      <FileLink evidence={evidence} light={dark} />
    </div>
  );
}

export function Problem({ error, retry }: { error: ApiError; retry?: () => void }) {
  return (
    <div className="problem" role="alert">
      <p>{error.message}</p>
      {retry && error.retryable && (
        <button type="button" className="button ghost" onClick={retry}>
          Try again
        </button>
      )}
    </div>
  );
}

export function Working({ children }: { children: React.ReactNode }) {
  return (
    <p className="working" role="status">
      <span className="spinner" aria-hidden="true" />
      {children}
    </p>
  );
}
