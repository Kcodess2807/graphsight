import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { AppLayout } from "./AppLayout";
import type { SuggestedTrace } from "./CommandPanel";
import {
  API_BASE,
  ApiError,
  fetchSuggestions,
  runTraceQuery,
  streamAnswer,
} from "@/lib/api";
import { usePageTitle } from "@/lib/usePageTitle";
import { MOCK_TRACE, QUERY_PRESETS } from "@/data/mockTrace";
import type { TraceState } from "@/types/trace";

const RECENT_KEY = "graphsight.memory.recent";

const EMPTY_TRACE: TraceState = {
  id: "trace_empty",
  query: "",
  computedAt: new Date(0).toISOString(),
  metrics: { queryTimeSec: 0 },
  graph: { nodes: [], edges: [] },
};

// says what actually failed; only an unreachable backend falls back to the sample
function failureNotice(err: unknown): string {
  const status = err instanceof ApiError ? err.status : 0;
  if (status === 429) return "Too many requests. Wait a minute, then rerun the trace.";
  if (status) return `The backend returned HTTP ${status}. Check its logs, then rerun the trace.`;
  return `Can't reach the backend at ${API_BASE}. Start it, then rerun the trace. Showing a sample graph for now.`;
}

function loadRecent(): string[] {
  try {
    const raw = localStorage.getItem(RECENT_KEY);
    return raw ? (JSON.parse(raw) as string[]) : [];
  } catch {
    return [];
  }
}

/**
 * Live memory-tool studio: runTraceQuery, then streamAnswer off the trace latency.
 * Falls back to the sample trace when the backend is unreachable.
 */
export function MemoryStudio() {
  usePageTitle("Studio");
  const [notice, setNotice] = useState<string | null>(null);
  const [trace, setTrace] = useState<TraceState>(EMPTY_TRACE);
  const [tracing, setTracing] = useState(false);
  const [answer, setAnswer] = useState<string | null>(null);
  const [recent, setRecent] = useState<string[]>(loadRecent);
  const [suggestions, setSuggestions] = useState<SuggestedTrace[]>(
    QUERY_PRESETS.map((p) => ({ label: p.label, query: p.label }))
  );
  // guards against a stale request overwriting a newer query's state
  const queryEpoch = useRef(0);

  // graph-aware suggestions from the backend; presets remain the fallback
  useEffect(() => {
    fetchSuggestions(6).then((rows) => {
      if (rows.length > 0) {
        setSuggestions(rows.map((s) => ({ label: s.query, query: s.query })));
      }
    });
  }, []);

  const rememberQuery = useCallback((q: string) => {
    setRecent((prev) => {
      const next = [q, ...prev.filter((r) => r !== q)].slice(0, 6);
      try {
        localStorage.setItem(RECENT_KEY, JSON.stringify(next));
      } catch {
        // storage full/blocked — recents just won't persist
      }
      return next;
    });
  }, []);

  const handleQuery = useCallback(
    async (q: string) => {
      const epoch = ++queryEpoch.current;
      setTracing(true);
      setAnswer(null);
      setNotice(null);
      rememberQuery(q);
      try {
        const state = await runTraceQuery(q);
        if (epoch !== queryEpoch.current) return;
        setTrace(state);
        const ctx = state.context?.trim();
        if (ctx) {
          const answerFailed = () => {
            if (epoch !== queryEpoch.current) return;
            setAnswer(null);
            setNotice("The trace finished, but the answer failed. Rerun the trace to try again.");
          };
          setAnswer(""); // stream in instead of popping whole
          streamAnswer(q, ctx, (partial) => {
            if (epoch === queryEpoch.current) setAnswer(partial);
          })
            .then((full) => {
              if (!full) answerFailed();
            })
            .catch(answerFailed);
        }
      } catch (err) {
        console.error("[Graphsight] live trace failed:", err);
        if (epoch !== queryEpoch.current) return;
        setNotice(failureNotice(err));
        if (!(err instanceof ApiError)) {
          setTrace({ ...MOCK_TRACE, id: `trace_${q}`, query: q });
        }
      } finally {
        if (epoch === queryEpoch.current) setTracing(false);
      }
    },
    [rememberQuery]
  );

  // new chat: blank the canvas
  const handleNewChat = useCallback(() => {
    queryEpoch.current++;
    setTrace(EMPTY_TRACE);
    setAnswer(null);
    setNotice(null);
    setTracing(false);
  }, []);

  // /studio?q=... runs that question on arrival (the demo page links here)
  const [searchParams] = useSearchParams();
  const startQuery = searchParams.get("q");
  const started = useRef(false);
  useEffect(() => {
    if (!startQuery || started.current) return;
    started.current = true;
    void handleQuery(startQuery);
  }, [startQuery, handleQuery]);

  return (
    <AppLayout
      trace={trace}
      tracing={tracing}
      answer={answer}
      notice={notice}
      suggestions={suggestions}
      recentQueries={recent}
      onQuery={handleQuery}
      onNewChat={handleNewChat}
    />
  );
}
