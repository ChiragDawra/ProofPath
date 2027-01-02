"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, useSyncExternalStore, type FormEvent } from "react";
import { Chip, CodeLine, Logo, Problem } from "@/components/ui";
import { api, EXAMPLE, toApiError, type ApiError } from "@/lib/api";
import { useJourney } from "@/lib/journey";

const ROLES = [
  ["cloud_devops", "Cloud / DevOps engineer"],
  ["sde", "Software engineer"],
  ["ai_ml", "AI / ML engineer"],
] as const;
const MAX_PDF = 4 * 1024 * 1024;
const DAY = 86_400_000;

const inDays = (days: number) => new Date(Date.now() + days * DAY).toISOString().slice(0, 10);
const never = () => () => {};
/** Empty while the page is built, so an old build never shows an old date. */
const useInDays = (days: number) => useSyncExternalStore(never, () => inDays(days), () => "");

export default function Start() {
  const router = useRouter();
  const { begin, refresh, journey, state } = useJourney();
  const tomorrow = useInDays(1);
  const inTwoMonths = useInDays(60);
  const [job, setJob] = useState<"post" | "role">("post");
  const [resume, setResume] = useState<"pdf" | "text">("pdf");
  const [problem, setProblem] = useState<ApiError | string | null>(null);
  const [sending, setSending] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const file = form.get("resume");
    if (file instanceof File && file.size > MAX_PDF) {
      setProblem("Your resume must be 4 MB or smaller.");
      return;
    }
    if (file instanceof File && !file.size) form.delete("resume");
    form.delete("_job");
    setProblem(null);
    setSending(true);
    try {
      const made = await api.create(form);
      begin(made.session_token, made.journey, made.warnings);
      router.push("/building");
    } catch (e) {
      setProblem(toApiError(e));
      setSending(false);
    }
  }

  async function openExample() {
    begin(EXAMPLE, null);
    await refresh();
    router.push("/map");
  }

  return (
    <div className="page start">
      <header className="start-top">
        <Logo />
        {state === "ready" && journey && (
          <Link className="button ghost" href={journey.stage === "planned" ? "/map" : "/building"}>
            Continue as {journey.github_username}
          </Link>
        )}
      </header>
      <main className="split">
        <section className="pitch">
          <h1 className="huge">Your resume says Kubernetes. Does your code?</h1>
          <p className="lead">
            ProofPath reads your public GitHub, finds the skills your code can prove, and plans only
            what is missing for the job you want.
          </p>
          <ul className="three">
            <li>
              <h2>Docker</h2>
              <Chip status="proven" />
              <div className="wide">
                <CodeLine number="1" text="FROM python:3.13-slim" dark />
                <span className="file">shop-api/Dockerfile</span>
              </div>
            </li>
            <li>
              <h2>Kubernetes</h2>
              <Chip status="claimed" />
              <p className="wide">On the resume. No file in any public repo shows it yet.</p>
            </li>
            <li>
              <h2>Helm</h2>
              <Chip status="missing" />
              <p className="wide">The job asks for it. Not on the resume, not in code.</p>
            </li>
          </ul>
        </section>

        <form className="card form" onSubmit={submit}>
          <h2>Check my skills</h2>

          <div>
            <label htmlFor="github">GitHub username</label>
            <input
              id="github"
              name="github_username"
              required
              maxLength={100}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
            />
            <p className="hint">Only public repos this account owns are read.</p>
          </div>

          {resume === "pdf" ? (
            <div>
              <label htmlFor="resume">Resume (PDF)</label>
              <input id="resume" name="resume" type="file" accept="application/pdf" required />
              <p className="hint">
                Up to 4 MB and 10 pages.{" "}
                <button type="button" className="link" onClick={() => setResume("text")}>
                  Paste the text instead
                </button>
              </p>
            </div>
          ) : (
            <div>
              <label htmlFor="resume-text">Resume text</label>
              <textarea id="resume-text" name="resume_text" rows={5} required maxLength={40_000} />
              <p className="hint">
                <button type="button" className="link" onClick={() => setResume("pdf")}>
                  Upload a PDF instead
                </button>
              </p>
            </div>
          )}

          <fieldset>
            <legend>Job you want</legend>
            <div className="tabs">
              <label>
                <input type="radio" name="_job" checked={job === "post"} onChange={() => setJob("post")} />
                Paste a job post
              </label>
              <label>
                <input type="radio" name="_job" checked={job === "role"} onChange={() => setJob("role")} />
                Pick a role
              </label>
            </div>
            {job === "post" ? (
              <textarea
                name="job_description"
                aria-label="Job post"
                rows={5}
                required
                maxLength={20_000}
                placeholder="Paste the whole post, including the requirements"
              />
            ) : (
              <select name="role" aria-label="Role" defaultValue="cloud_devops">
                {ROLES.map(([id, name]) => (
                  <option key={id} value={id}>
                    {name}
                  </option>
                ))}
              </select>
            )}
          </fieldset>

          <div className="two">
            <div>
              <label htmlFor="hours">Hours per week</label>
              <input
                id="hours"
                name="hours_per_week"
                type="number"
                min={1}
                max={60}
                defaultValue={10}
                required
              />
            </div>
            <div>
              <label htmlFor="deadline">Be ready by</label>
              <input
                id="deadline"
                name="deadline"
                type="date"
                key={inTwoMonths}
                min={tomorrow}
                defaultValue={inTwoMonths}
                required
              />
            </div>
          </div>

          <p className="hint">
            Our own code reads your resume, and it is never sent to an AI model. The job post, your
            public code, quiz answers and questions go to Google Gemini or Groq. Everything is
            deleted after 30 days, or when you press delete.
          </p>

          {typeof problem === "string" ? (
            <p className="problem" role="alert">
              {problem}
            </p>
          ) : (
            problem && <Problem error={problem} />
          )}
          <button className="button big" disabled={sending}>
            {sending ? "Reading your resume and the job" : "Check my skills"}
          </button>
          <p className="center">
            <button type="button" className="link" onClick={openExample} disabled={sending}>
              Look around with an example profile
            </button>
          </p>
        </form>
      </main>
    </div>
  );
}
