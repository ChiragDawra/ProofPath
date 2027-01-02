"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, ApiError, session, toApiError } from "./api";
import type { Journey, RescanResult } from "./types";

type State = "loading" | "ready" | "none" | "error";

interface Store {
  journey: Journey | null;
  state: State;
  error: ApiError | null;
  /** Warnings from the API that the user should see. */
  notices: string[];
  /** The last re-scan, until the user closes it. */
  news: RescanResult | null;
  refresh: () => Promise<Journey | null>;
  begin: (token: string, journey: Journey | null, notices?: string[]) => void;
  addNotices: (notices: string[]) => void;
  rescan: () => Promise<void>;
  closeNews: () => void;
  forget: () => void;
}

const Context = createContext<Store | null>(null);

export function useJourney() {
  const store = useContext(Context);
  if (!store) throw new Error("useJourney needs JourneyProvider");
  return store;
}

export function JourneyProvider({ children }: { children: React.ReactNode }) {
  const [journey, setJourney] = useState<Journey | null>(null);
  const [state, setState] = useState<State>("loading");
  const [error, setError] = useState<ApiError | null>(null);
  const [notices, setNotices] = useState<string[]>([]);
  const [news, setNews] = useState<RescanResult | null>(null);

  const forget = useCallback(() => {
    session.clear();
    setJourney(null);
    setNews(null);
    setNotices([]);
    setError(null);
    setState("none");
  }, []);

  const refresh = useCallback(async () => {
    try {
      const found = session.get() ? await api.journey() : null;
      setJourney(found);
      setError(null);
      setState(found ? "ready" : "none");
      return found;
    } catch (e) {
      const problem = toApiError(e);
      if (problem.status === 401) {
        forget(); // the journey was deleted or is over 30 days old
        return null;
      }
      setError(problem);
      setState("error");
      return null;
    }
  }, [forget]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the session lives in the browser only
    void refresh();
  }, [refresh]);

  const begin = useCallback((token: string, created: Journey | null, warnings: string[] = []) => {
    session.clear();
    session.set(token);
    setJourney(created);
    setNotices(warnings);
    setNews(null);
    setError(null);
    setState(created ? "ready" : "loading");
  }, []);

  const addNotices = useCallback(
    (more: string[]) => setNotices((now) => [...new Set([...now, ...more])]),
    [],
  );

  const rescan = useCallback(async () => {
    setNews(null);
    let result: RescanResult;
    try {
      result = await api.rescan();
    } finally {
      await refresh(); // the server may have finished even if its answer got lost
    }
    setNotices(result.warnings ?? []);
    setNews(result);
  }, [refresh]);

  const closeNews = useCallback(() => setNews(null), []);

  const store = useMemo(
    () => ({
      journey, state, error, notices, news, refresh, begin, addNotices, rescan, closeNews, forget,
    }),
    [journey, state, error, notices, news, refresh, begin, addNotices, rescan, closeNews, forget],
  );
  return <Context value={store}>{children}</Context>;
}
