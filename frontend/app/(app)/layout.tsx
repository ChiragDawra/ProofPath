"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Ask } from "@/components/ask";
import { News } from "@/components/news";
import { Logo, Problem, Working } from "@/components/ui";
import { api, session, toApiError, type ApiError } from "@/lib/api";
import { useJourney } from "@/lib/journey";

const NAV = [
  ["/map", "Skill map"],
  ["/plan", "Plan"],
  ["/report", "Report"],
] as const;

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const at = usePathname();
  const { journey, state, error, notices, refresh, forget } = useJourney();
  const [asking, setAsking] = useState(false);
  const unfinished = journey && journey.stage !== "planned";

  useEffect(() => {
    if (state === "none") router.replace("/");
    else if (unfinished) router.replace("/building");
  }, [state, unfinished, router]);

  if (!journey || unfinished)
    return (
      <main className="page narrow building">
        <Logo />
        {state === "error" && error ? (
          <Problem error={error} retry={refresh} />
        ) : (
          <Working>Opening your skill map</Working>
        )}
      </main>
    );

  const example = session.isExample();
  return (
    <>
      <a className="skip" href="#content">
        Skip to content
      </a>
      {example && (
        <aside className="example" aria-label="About this profile">
          <p>
            <strong>Example profile.</strong> This person, their repos and their answers are
            invented.
          </p>
          <button
            type="button"
            className="link"
            onClick={() => {
              forget();
              router.push("/");
            }}
          >
            Check my own skills
          </button>
        </aside>
      )}
      <header className="top">
        <div className="page">
          <Link href="/map" className="home">
            <Logo />
          </Link>
          <nav aria-label="Main">
            {NAV.map(([href, name]) => (
              <Link
                key={href}
                href={href}
                aria-current={at === href || (href === "/plan" && at === "/quiz") ? "page" : undefined}
              >
                {name}
              </Link>
            ))}
          </nav>
          <span className="who">
            {journey.github_username}, aiming for {journey.role_title}
          </span>
          <button type="button" className="button ghost small" onClick={() => setAsking(true)}>
            Ask ProofPath
          </button>
        </div>
      </header>
      <main id="content" className="page body">
        {(at === "/map" || at === "/plan") && <News />}
        {notices.map((notice) => (
          <p key={notice} className="notice">
            {notice}
          </p>
        ))}
        {children}
      </main>
      <footer className="page foot">{!example && <Forget />}</footer>
      <Ask open={asking} close={() => setAsking(false)} />
    </>
  );
}

function Forget() {
  const router = useRouter();
  const { forget } = useJourney();
  const dialog = useRef<HTMLDialogElement>(null);
  const [error, setError] = useState<ApiError | null>(null);

  async function remove() {
    try {
      await api.remove();
      forget();
      router.push("/");
    } catch (e) {
      setError(toApiError(e));
    }
  }

  return (
    <>
      <button type="button" className="link" onClick={() => dialog.current?.showModal()}>
        Delete my data
      </button>
      <dialog ref={dialog} className="confirm" aria-labelledby="forget-title">
        <h2 id="forget-title">Delete your data?</h2>
        <p>
          This removes your resume text, skill map, plan and quiz answers. It cannot be undone. Your
          GitHub is not touched.
        </p>
        {error && <Problem error={error} />}
        <div className="row">
          <button type="button" className="button" onClick={remove}>
            Delete my data
          </button>
          <button type="button" className="button ghost" onClick={() => dialog.current?.close()}>
            Keep it
          </button>
        </div>
      </dialog>
    </>
  );
}
