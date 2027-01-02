"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

const PAGES = ["/building", "/map", "/plan", "/quiz", "/report"];
const ROUND = 2500;
const MESSAGE_AFTER = 2; // rounds
const STOP_AFTER = 12;

/**
 * Keeps page changes working when the connection goes silent without closing. Every page is loaded
 * early. If one still does not open, this shows a message and helps the browser to recover.
 */
export function Stalled() {
  const router = useRouter();
  const at = usePathname();
  const [late, setLate] = useState<{ from: string; to: string } | null>(null);

  useEffect(() => PAGES.forEach((page) => router.prefetch(page)), [router]);

  useEffect(() => {
    let timer: ReturnType<typeof setInterval>;
    const begin = (event: Event) => {
      clearInterval(timer);
      setLate(null);
      const from = location.pathname;
      const to = new URL((event as CustomEvent<string>).detail, location.href);
      if (to.pathname === from) return;
      let round = 0;
      timer = setInterval(() => {
        round += 1;
        if (location.pathname !== from || round > STOP_AFTER) return clearInterval(timer);
        // Browsers only test a silent connection when a new request starts on it. Once they find
        // it dead, they repeat the waiting requests on a new one.
        fetch("/icon.svg", { method: "HEAD", cache: "no-store" }).catch(() => {});
        if (round === MESSAGE_AFTER) setLate({ from, to: to.href });
      }, ROUND);
    };
    window.addEventListener("page-change", begin);
    return () => {
      clearInterval(timer);
      window.removeEventListener("page-change", begin);
    };
  }, []);

  if (late?.from !== at) return null;
  return (
    <div className="problem stalled" role="alert">
      <p>Still trying to open the page. Your connection may have dropped.</p>
      {/* A full load, because what the page waits for may never arrive. */}
      <button type="button" className="button ghost" onClick={() => location.assign(late.to)}>
        Try again
      </button>
    </div>
  );
}
