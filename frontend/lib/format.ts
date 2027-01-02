import type { Evidence, Objective, Plan, Skill } from "./types";

/** "2027-03-15" as "15 March". Plain dates have no time zone, so read them as UTC. */
export const day = (date: string) =>
  new Date(`${date}T00:00:00Z`).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "long",
    timeZone: "UTC",
  });

export const moment = (time: string) =>
  new Date(time).toLocaleString("en-GB", {
    day: "numeric",
    month: "long",
    hour: "2-digit",
    minute: "2-digit",
  });

export const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** "shop-api: k8s/api.yaml" as a path. */
export const path = (e: Evidence) => e.label.replace(": ", "/");
export const lineNumber = (e: Evidence) => e.url?.match(/#L(\d+)/)?.[1] ?? "";

export const proofs = (s: Skill) => s.evidence.filter((e) => e.kind === "repo_file" && e.accepted);
export const refused = (s: Skill) =>
  s.evidence.filter((e) => e.kind === "repo_file" && !e.accepted);

export const goals = (plan: Plan | null | undefined): Objective[] =>
  plan?.weeks.flatMap((w) => w.objectives) ?? [];
