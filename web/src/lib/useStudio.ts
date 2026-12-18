"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import type { StudioState } from "./types";

/** The studio state, refreshed every 1.5 s while something runs in the background. */
export function useStudio() {
  const [state, setState] = useState<StudioState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const refresh = useCallback(async () => {
    try {
      const next = await api.state();
      setState(next);
      setError(null);
      return next;
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong.");
      return null;
    }
  }, []);

  useEffect(() => {
    let stopped = false;
    const tick = async () => {
      const next = await refresh();
      if (stopped) return;
      const running = next?.task?.state === "running";
      timer.current = setTimeout(tick, running ? 1500 : next ? 8000 : 4000);
    };
    void tick();
    return () => {
      stopped = true;
      if (timer.current) clearTimeout(timer.current);
    };
  }, [refresh]);

  return { state, error, refresh, setError };
}
