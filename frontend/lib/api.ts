import { answerExample } from "./example";
import type {
  ChatAnswer,
  GapResult,
  GradeResponse,
  Journey,
  JourneyCreated,
  Plan,
  ProfileResult,
  Quiz,
  Report,
  RescanResult,
  SubmittedAnswer,
} from "./types";

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "https://proof-path-api.vercel.app";
const KEY = "proofpath-session";
export const EXAMPLE = "example";

export class ApiError extends Error {
  constructor(
    public code: string,
    message: string,
    public retryable: boolean,
    public status = 0,
  ) {
    super(message);
  }
}

export function toApiError(error: unknown): ApiError {
  if (error instanceof ApiError) return error;
  return new ApiError("unexpected", "Something went wrong.", true);
}

export const session = {
  get: () => localStorage.getItem(KEY),
  set: (token: string) => localStorage.setItem(KEY, token),
  clear: () => {
    localStorage.removeItem(KEY);
    sessionStorage.clear();
  },
  isExample: () => typeof window !== "undefined" && localStorage.getItem(KEY) === EXAMPLE,
};

async function call<T>(method: string, path: string, body?: FormData | object): Promise<T> {
  if (session.isExample() && path !== "/journeys") return answerExample<T>(method, path, body);
  const headers: Record<string, string> = {};
  const token = session.get();
  if (token) headers.Authorization = `Bearer ${token}`;
  const form = body instanceof FormData;
  if (body && !form) headers["Content-Type"] = "application/json";

  let response: Response;
  try {
    response = await fetch(BASE + path, {
      method,
      headers,
      body: form ? body : body ? JSON.stringify(body) : undefined,
      // Reading is quick and safe to repeat. The other steps can take a minute, so they may wait.
      signal: method === "GET" ? AbortSignal.timeout(20_000) : undefined,
    });
  } catch {
    throw new ApiError("network", "The connection to ProofPath was lost.", true);
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (response.ok && data) return data as T;
  const error = data?.error;
  if (error) throw new ApiError(error.code, error.message, error.retryable, response.status);
  // Vercel answers by itself when a file is over its own limit, without our JSON.
  if (response.status === 413)
    throw new ApiError("too_large", "Your resume must be 4 MB or smaller.", false, 413);
  throw new ApiError("unexpected", "ProofPath did not answer properly.", true);
}

export const api = {
  create: (form: FormData) => call<JourneyCreated>("POST", "/journeys", form),
  journey: () => call<Journey>("GET", "/journeys/current"),
  remove: () => call<void>("DELETE", "/journeys/current"),
  report: () => call<Report>("GET", "/journeys/current/report"),
  profile: () => call<ProfileResult>("POST", "/agent/profile"),
  gaps: () => call<GapResult>("POST", "/agent/gaps"),
  plan: () => call<Plan>("POST", "/agent/plan"),
  rescan: () => call<RescanResult>("POST", "/agent/rescan"),
  quiz: (objective_id: string) => call<Quiz>("POST", "/agent/quiz", { objective_id }),
  grade: (quizId: string, answers: SubmittedAnswer[]) =>
    call<GradeResponse>("POST", `/agent/quiz/${encodeURIComponent(quizId)}/grade`, { answers }),
  chat: (message: string) => call<ChatAnswer>("POST", "/agent/chat", { message }),
};
