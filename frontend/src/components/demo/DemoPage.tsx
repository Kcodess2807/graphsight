// /demo: read a repository into the graph, ask it, teach it a fact, ask again.
// On your own machine it talks to the engine at API_BASE. Everywhere else, and when no engine
// is running, it plays the recording.
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, ArrowRight, Loader2 } from "lucide-react";
import { cn } from "@/lib/utils";
import { usePageTitle } from "@/lib/usePageTitle";
import { CARD } from "@/components/landing/_shared";
import { LogoMark } from "@/components/Wordmark";
import {
  API_BASE,
  ApiError,
  demoIngest,
  demoRemember,
  demoRetract,
  demoSnapshots,
  engineIsUp,
  fetchTrace,
  streamAnswer,
  type IngestResult,
  type TraceResponse,
} from "@/lib/api";
import { Answered, BTN, BTN_QUIET, CHIP, GraphStats, INPUT, Problem, Step } from "./parts";
import { RecordedDemo } from "./RecordedDemo";

// a subset of graphsight_memory.RELATIONS; the API refuses anything else
const RELATIONS = ["OWNED_BY", "MAINTAINED_BY", "REVIEWER", "APPROVER", "BLOCKED_BY", "DEPENDS_ON"];

const message = (e: unknown) =>
  e instanceof ApiError ? e.message : "The engine did not answer. Check that the API is still running.";

/* ── ask the graph: facts, scores, and the answer written from them ── */

type Asked = { trace: TraceResponse; ms: number };

function Ask({ suggestions, hint, onAsked }: { suggestions: string[]; hint?: string; onAsked?: (q: string) => void }) {
  const id = useId();
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [asked, setAsked] = useState<Asked | null>(null);
  const [answer, setAnswer] = useState("");
  const [error, setError] = useState("");
  const run = useRef(0);

  async function ask(question: string) {
    const text = question.trim();
    if (!text || busy) return;
    const mine = ++run.current;
    setQ(text);
    onAsked?.(text);
    setBusy(true);
    setError("");
    setAnswer("");
    setAsked(null);
    try {
      const t0 = performance.now();
      const trace = await fetchTrace(text);
      if (mine !== run.current) return;
      setAsked({ trace, ms: performance.now() - t0 });
      await streamAnswer(text, trace.context ?? "", (partial) => mine === run.current && setAnswer(partial));
    } catch (e) {
      if (mine === run.current) setError(message(e));
    } finally {
      if (mine === run.current) setBusy(false);
    }
  }

  return (
    <div>
      <form
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          void ask(q);
        }}
        className="flex flex-col gap-2 sm:flex-row"
      >
        <label htmlFor={id} className="sr-only">Question</label>
        <input
          id={id}
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Who reviewed the last PR?"
          autoComplete="off"
          className={INPUT}
        />
        <button type="submit" disabled={busy || !q.trim()} className={cn(BTN, "shrink-0")}>
          {busy && <Loader2 aria-hidden className="h-4 w-4 animate-spin motion-reduce:animate-none" />}
          {busy ? "Asking" : "Ask"}
        </button>
      </form>
      <div className="mt-2.5 flex flex-wrap gap-2">
        {suggestions.map((s) => (
          <button key={s} type="button" disabled={busy} onClick={() => void ask(s)} className={CHIP}>
            {s}
          </button>
        ))}
      </div>
      {hint && <p className="mt-2 text-[13px] text-zinc-500">{hint}</p>}
      {error && <Problem>{error}</Problem>}

      <div aria-live="polite">
        {asked && (
          <Answered key={asked.trace.query} trace={asked.trace} ms={asked.ms} answer={answer} busy={busy} />
        )}
      </div>
    </div>
  );
}

/* ── the page ── */

const ON_THIS_MACHINE = /^(localhost|127\.0\.0\.1)$/.test(window.location.hostname);

export function DemoPage() {
  usePageTitle("Try it");
  const [up, setUp] = useState<boolean | null>(ON_THIS_MACHINE ? null : false);
  const [snapshots, setSnapshots] = useState<string[]>([]);
  const [repo, setRepo] = useState("pallets/click");
  const [reading, setReading] = useState<string | null>(null);
  const [graph, setGraph] = useState<IngestResult | null>(null);
  const [ingestError, setIngestError] = useState("");
  const [lastQ, setLastQ] = useState("");

  const [subject, setSubject] = useState("");
  const [relation, setRelation] = useState(RELATIONS[0]);
  const [object, setObject] = useState("payments team");
  const [source, setSource] = useState("standup");
  const [writing, setWriting] = useState(false);
  const [log, setLog] = useState<string[]>([]);
  const [factError, setFactError] = useState("");

  useEffect(() => {
    if (!ON_THIS_MACHINE) return;
    void engineIsUp().then((ok) => {
      setUp(ok);
      if (ok) void demoSnapshots().then(setSnapshots);
    });
  }, []);

  async function read(name: string, snapshot: boolean) {
    if (reading) return;
    setReading(name);
    setIngestError("");
    try {
      const g = await demoIngest(name, snapshot);
      setGraph(g);
      setLastQ("");
      setRepo(g.repo);
      setSubject(g.example?.file ?? "");
      setLog([]);
      setFactError("");
    } catch (e) {
      setIngestError(message(e));
    } finally {
      setReading(null);
    }
  }

  async function write(kind: "remember" | "replace" | "retract") {
    if (writing) return;
    setWriting(true);
    setFactError("");
    const fact = `${subject.trim()} ${relation} ${object.trim()}`;
    try {
      if (kind === "retract") {
        const r = await demoRetract(subject, relation);
        setLog((l) => [...l, r.ended ? `Retracted: ${subject.trim()} ${relation} now has no value.` : `Nothing to retract: no live ${relation} fact on ${subject.trim()}.`]);
      } else {
        const r = await demoRemember(subject, relation, object, source, kind === "replace");
        setLog((l) => [...l, kind === "replace" ? `Replaced ${r.replaced} older fact${r.replaced === 1 ? "" : "s"} with: ${fact}` : `Remembered: ${fact}`]);
      }
    } catch (e) {
      setFactError(message(e));
    } finally {
      setWriting(false);
    }
  }

  const ex = graph?.example;
  // what step 4 opens: the last question asked, or one this repo can answer
  const question = lastQ || (ex ? `Who authored PR #${ex.pr}?` : "Explain the most recent changes");
  const ready = !!graph;
  const canWrite = !!subject.trim() && !writing;

  return (
    <div className="m-light min-h-dvh bg-paper font-sans antialiased">
      <header className="border-b border-zinc-200 bg-white">
        <div className="mx-auto flex h-16 max-w-4xl items-center justify-between px-5">
          <Link to="/" className="flex items-center gap-2 rounded-lg focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#131316]">
            <LogoMark />
            <span className="text-[16px] font-bold tracking-tight text-[#131316]">Graphsight</span>
          </Link>
          <Link to="/" className="inline-flex items-center gap-1.5 py-2 text-sm font-semibold text-zinc-600 hover:text-[#131316]">
            <ArrowLeft aria-hidden className="h-4 w-4" /> Home
          </Link>
        </div>
      </header>

      <main tabIndex={-1} className="mx-auto max-w-4xl px-5 py-10 outline-none sm:py-14">
        <p className="text-xs font-bold uppercase tracking-[0.2em] text-emerald-700">Try it</p>
        <h1 className="mt-3 font-display text-3xl font-bold leading-tight tracking-[-0.02em] text-[#131316] sm:text-4xl">
          {up ? "Give it a repository, then " : "Pick a repository, then "}
          <span className="rounded-md bg-[#C8F169] px-1.5">{up ? "ask it anything" : "see what it knows"}</span>
        </h1>
        <p className="mt-3 max-w-2xl text-[15px] leading-relaxed text-zinc-600">
          Read a GitHub repository into a typed graph, ask it questions, tell it a fact GitHub doesn’t hold, and see the
          two joined in one answer.
        </p>

        {up === null && <p role="status" className="mt-8 text-sm text-zinc-600">Looking for the engine on this machine…</p>}

        {up === false && ON_THIS_MACHINE && (
          <div className={cn(CARD, "mt-8 p-5")} role="status">
            <h2 className="font-display text-lg font-bold text-[#131316]">The engine isn’t running</h2>
            <p className="mt-1 text-sm leading-relaxed text-zinc-600">
              This is a recording. To load your own repository here, start the engine at{" "}
              <span translate="no" className="font-mono">{API_BASE}</span> and reload. If your browser asks to let this
              page reach your local network, allow it.
            </p>
            <pre translate="no" className="mt-3 overflow-x-auto rounded-lg bg-[#131316] p-3 font-mono text-[12px] leading-relaxed text-zinc-100">
{`cd backend
python -m uvicorn api:app --port 8000`}
            </pre>
          </div>
        )}

        {up === false && <RecordedDemo />}

        {up && (
          <div className="mt-8 space-y-6">
            <Step n={1} title="Read a repository" sub="Merged PRs, issues and commits become nodes. Who authored, reviewed, reported and touched what become typed edges.">
              <form
                onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  void read(repo, false);
                }}
                className="flex flex-col gap-2 sm:flex-row"
              >
                <label htmlFor="repo" className="sr-only">Repository, as owner/name</label>
                <input
                  id="repo"
                  value={repo}
                  onChange={(e) => setRepo(e.target.value)}
                  placeholder="owner/name"
                  spellCheck={false}
                  autoCapitalize="off"
                  autoComplete="off"
                  disabled={!!reading}
                  className={cn(INPUT, "font-mono")}
                />
                <button type="submit" disabled={!!reading || !repo.trim()} className={cn(BTN, "shrink-0")}>
                  {reading && <Loader2 aria-hidden className="h-4 w-4 animate-spin motion-reduce:animate-none" />}
                  {reading ? "Reading" : "Read from GitHub"}
                </button>
              </form>
              {snapshots.length > 0 && (
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <span className="text-[13px] text-zinc-600">Or load a frozen copy, with no network:</span>
                  {snapshots.map((s) => (
                    <button key={s} type="button" disabled={!!reading} onClick={() => void read(s, true)} className={cn(CHIP, "font-mono")}>
                      {s}
                    </button>
                  ))}
                </div>
              )}
              <p aria-live="polite" className="mt-3 text-sm text-zinc-600">
                {reading && `Reading ${reading}: fetching 15 PRs with their files and reviews, 15 issues and 15 commits, then embedding each node. A live read takes about 30 seconds.`}
              </p>
              {ingestError && <Problem>{ingestError}</Problem>}

              {graph && !reading && (
                <div className="mt-2">
                  <p className="text-sm text-[#131316]">
                    <span translate="no" className="font-mono font-bold">{graph.repo}</span> is loaded,{" "}
                    {graph.source === "github" ? `read live from GitHub in ${graph.fetch_seconds}s` : "from a frozen snapshot"}, built in {graph.build_seconds}s.
                  </p>
                  <GraphStats graph={graph} />
                </div>
              )}
            </Step>

            <Step n={2} locked={!ready} title="Ask it" sub="A question about who or which follows the edges. A question asking to explain leans on text similarity. Each answer lists the facts it was written from.">
              <Ask
                onAsked={setLastQ}
                key={`ask-${graph?.repo}-${graph?.nodes}`}
                suggestions={
                  ex
                    ? [`Who authored PR #${ex.pr}?`, `Which PR touches ${ex.file}, and who wrote it?`, "Explain the most recent changes"]
                    : ["Who authored the most recent PR?", "Explain the most recent changes"]
                }
              />
            </Step>

            <Step n={3} locked={!ready} title="Tell it something GitHub doesn't know" sub="Who owns a file is not in GitHub. Store it as a fact, then ask a question that needs both the fact and the history.">
              <div className="grid gap-2 sm:grid-cols-[1.4fr_1fr_1fr_0.8fr]">
                <label className="text-[12px] font-bold text-zinc-600">
                  Subject
                  <input value={subject} onChange={(e) => setSubject(e.target.value)} spellCheck={false} autoComplete="off" className={cn(INPUT, "mt-1 font-mono font-normal")} />
                </label>
                <label className="text-[12px] font-bold text-zinc-600">
                  Relation
                  <select value={relation} onChange={(e) => setRelation(e.target.value)} className={cn(INPUT, "mt-1 font-mono font-normal")}>
                    {RELATIONS.map((r) => (
                      <option key={r}>{r}</option>
                    ))}
                  </select>
                </label>
                <label className="text-[12px] font-bold text-zinc-600">
                  Object
                  <input value={object} onChange={(e) => setObject(e.target.value)} autoComplete="off" className={cn(INPUT, "mt-1 font-normal")} />
                </label>
                <label className="text-[12px] font-bold text-zinc-600">
                  Source
                  <input value={source} onChange={(e) => setSource(e.target.value)} autoComplete="off" className={cn(INPUT, "mt-1 font-normal")} />
                </label>
              </div>
              <div className="mt-3 flex flex-wrap gap-2">
                <button type="button" disabled={!canWrite || !object.trim()} onClick={() => void write("remember")} className={BTN}>
                  Remember
                </button>
                <button type="button" disabled={!canWrite || !object.trim()} onClick={() => void write("replace")} className={BTN_QUIET}>
                  Replace the old value
                </button>
                <button type="button" disabled={!canWrite} onClick={() => void write("retract")} className={BTN_QUIET}>
                  Retract
                </button>
              </div>
              <p className="mt-2 text-[13px] text-zinc-500">
                Replace ends the older fact and keeps it as history. Retract ends it with nothing in its place. Facts read from GitHub can't be changed here.
              </p>
              {factError && <Problem>{factError}</Problem>}
              <ol aria-live="polite" className="mt-3 space-y-1">
                {log.map((line, i) => (
                  <li key={i} translate="no" className="rounded-lg border border-emerald-600 bg-emerald-50 px-2.5 py-1.5 font-mono text-[12px] text-[#131316]">
                    {line}
                  </li>
                ))}
              </ol>

              <h3 className="mt-6 text-sm font-bold text-[#131316]">Now ask something that needs it</h3>
              <div className="mt-2">
                <Ask
                  onAsked={setLastQ}
                  key={`join-${graph?.repo}-${graph?.nodes}`}
                  suggestions={[
                    `Who authored the PR that touches the file the ${object.trim() || "payments team"} owns?`,
                    `Which team owns ${subject.trim() || "this file"}?`,
                  ]}
                  hint={ex ? `The first question takes three hops: team → file → PR → author. For ${ex.file} the author is ${ex.author}.` : undefined}
                />
              </div>
            </Step>

            <Step n={4} title="See the rest" sub="The same engine drawn as a graph, and the tracing half of the project.">
              <ul className="grid gap-3 sm:grid-cols-3">
                {(graph
                  ? [
                      ...(import.meta.env.DEV || import.meta.env.VITE_ENABLE_STUDIO === "1"
                        ? [{
                            to: `/studio?q=${encodeURIComponent(question)}`,
                            title: "Open the Studio",
                            body: `${graph.repo} as a graph, with the path for “${question}” highlighted.`,
                          }]
                        : []),
                      {
                        to: `/memory/import?src=${encodeURIComponent(
                          `${API_BASE}/api/demo/agent-trace?repo=${encodeURIComponent(graph.repo)}&question=${encodeURIComponent(lastQ)}`
                        )}`,
                        title: "Trace an agent run",
                        body: `A LangGraph agent answers over ${graph.repo}. See what it retrieved and what its answer used. Reads GitHub live, about 5 seconds.`,
                      },
                      { to: "/memory/import", title: "Open your own trace", body: "Drop in a run recorded by graphsight-langgraph from your own agent." },
                    ]
                  : [{ to: "/memory/preview", title: "Sample trace", body: "Read a repository above to use it here. Until then, this is a recorded run on mock data." }]
                ).map((c) => (
                  <li key={c.title}>
                    <Link
                      to={c.to}
                      className="block h-full rounded-lg border border-[#131316] bg-white p-3 transition-colors duration-150 hover:bg-zinc-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-600"
                    >
                      <span className="flex items-center gap-1.5 text-sm font-bold text-[#131316]">
                        {c.title} <ArrowRight aria-hidden className="h-4 w-4" />
                      </span>
                      <span className="mt-1 block text-[13px] leading-relaxed text-zinc-600">{c.body}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            </Step>
          </div>
        )}
      </main>
    </div>
  );
}
