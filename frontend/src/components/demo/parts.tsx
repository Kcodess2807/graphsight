// Pieces shared by the live and the recorded demo.
import { useState, type ReactNode } from "react";
import { cn } from "@/lib/utils";
import { BTN_PRIMARY, CARD } from "@/components/landing/_shared";
import { parseFacts, type IngestResult, type TraceResponse } from "@/lib/api";

export const INPUT =
  "w-full rounded-lg border border-[#131316] bg-white px-3 py-2 text-base text-[#131316] placeholder:text-zinc-500 sm:text-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-600 disabled:bg-zinc-100 disabled:text-zinc-500";
export const BTN = cn(BTN_PRIMARY, "inline-flex min-h-10 items-center justify-center gap-2 px-4 text-sm disabled:cursor-not-allowed disabled:bg-zinc-400");
export const BTN_QUIET =
  "inline-flex min-h-10 items-center justify-center rounded-lg border border-[#131316] bg-white px-4 text-sm font-semibold text-[#131316] transition-colors duration-150 hover:bg-zinc-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#131316] disabled:cursor-not-allowed disabled:border-zinc-300 disabled:text-zinc-400";
export const CHIP =
  "rounded-full border border-zinc-300 bg-white px-3 py-1.5 text-left text-[13px] font-medium text-zinc-700 transition-colors duration-150 hover:border-[#131316] hover:text-[#131316] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-600 disabled:cursor-not-allowed disabled:opacity-50";

export function Step({ n, title, sub, locked, children }: { n: number; title: string; sub: string; locked?: boolean; children: ReactNode }) {
  return (
    <section aria-labelledby={`step-${n}`} className={cn(CARD, "p-5 sm:p-7", locked && "bg-zinc-50 shadow-none")}>
      <div className="flex items-start gap-3">
        <span aria-hidden className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-[#C8F169] font-mono text-sm font-bold text-[#131316]">
          {n}
        </span>
        <div>
          <h2 id={`step-${n}`} className="font-display text-xl font-bold tracking-tight text-[#131316]">{title}</h2>
          <p className="mt-1 text-sm leading-relaxed text-zinc-600">{sub}</p>
        </div>
      </div>
      <div className="mt-5">{locked ? <p className="text-sm text-zinc-500">Read a repository first.</p> : children}</div>
    </section>
  );
}

export function Problem({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className="mt-3 rounded-lg border border-red-700 bg-red-50 px-3 py-2 text-sm text-red-800">
      {children}
    </p>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-zinc-300 bg-white px-3 py-2">
      <dt className="text-[12px] font-bold uppercase tracking-wider text-zinc-500">{label}</dt>
      <dd className="mt-0.5 font-mono text-lg font-bold text-[#131316]">{value}</dd>
    </div>
  );
}

export function GraphStats({ graph }: { graph: IngestResult }) {
  const relations = Object.entries(graph.by_relation).sort((a, b) => b[1] - a[1]);
  const widest = relations[0]?.[1] ?? 1;
  return (
    <>
      <dl className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Stat label="Records read" value={String(graph.records.pulls + graph.records.issues + graph.records.commits)} />
        <Stat label="Nodes" value={String(graph.nodes)} />
        <Stat label="Typed edges" value={String(graph.edges)} />
        <Stat label="Vector size" value="384" />
      </dl>
      <table className="mt-4 w-full text-left text-[13px]">
        <caption className="pb-1.5 text-left text-[12px] font-bold uppercase tracking-wider text-zinc-500">Edges by relation</caption>
        <tbody>
          {relations.map(([name, count]) => (
            <tr key={name}>
              <th scope="row" translate="no" className="w-28 py-1 pr-3 font-mono text-[12px] font-bold text-[#131316]">{name}</th>
              <td className="py-1">
                <span className="flex items-center gap-2">
                  <span aria-hidden className="h-2.5 rounded-sm bg-emerald-600" style={{ width: `${Math.max(2, (count / widest) * 70)}%` }} />
                  <span className="font-mono text-[12px] text-zinc-700">{count}</span>
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

// the model writes **bold** and `code`; nothing else needs rendering
const marked = (text: string) =>
  text.split(/(\*\*[^*]+\*\*|`[^`]+`)/).map((t, i) =>
    t.startsWith("**") ? <strong key={i}>{t.slice(2, -2)}</strong>
    : t.startsWith("`") ? <code key={i} translate="no" className="break-words font-mono text-[0.9em]">{t.slice(1, -1)}</code>
    : t
  );

/* ── one answer: the facts, the scores, and what was written from them ── */

export function Answered({ trace, ms, answer, busy }: { trace: TraceResponse; ms: number; answer: string; busy?: boolean }) {
  const [allFacts, setAllFacts] = useState(false);
  const facts = parseFacts(trace.facts);
  // told facts first: they are what this step is about
  const ordered = [...facts.filter((f) => f.remembered), ...facts.filter((f) => !f.remembered)];
  const shown = allFacts ? ordered : ordered.slice(0, 16);
  const intent = trace.trace_log.intent;
  return (
    <div className="mt-5 space-y-4">
      <p className="font-mono text-[12px] text-zinc-600">
        <span className="font-bold text-[#131316]">{intent.type}</span> question · vector weight {intent.alpha} · graph
        weight {intent.beta} · {facts.length} facts · retrieved in {Math.round(ms)} ms
      </p>

      <div className="rounded-lg border border-[#131316] bg-[#FAFAFB] px-4 py-3">
        <h3 className="text-[12px] font-bold uppercase tracking-wider text-emerald-700">Answer</h3>
        <p className="mt-1 whitespace-pre-wrap text-[15px] leading-relaxed text-[#131316]">
          {answer ? marked(answer) : (busy ? "Writing the answer from the facts below…" : "No answer came back. The facts below are what was retrieved.")}
        </p>
      </div>

      <div>
        <h3 className="text-[12px] font-bold uppercase tracking-wider text-zinc-500">
          Facts given to the model ({facts.length})
        </h3>
        {facts.length === 0 ? (
          <p className="mt-2 text-sm text-zinc-600">No facts matched. Try one of the suggested questions.</p>
        ) : (
          <ul className="mt-2 grid gap-1.5 sm:grid-cols-2">
            {shown.map((f, i) => (
              <li
                key={`${f.text}-${i}`}
                className={cn("rounded-lg border px-2.5 py-2", f.remembered ? "border-emerald-600 bg-emerald-50" : "border-zinc-300 bg-white")}
              >
                <p translate="no" className="break-words font-mono text-[12px] font-bold leading-normal text-[#131316]">{f.text}</p>
                <p className="mt-0.5 text-[12px] text-zinc-600">
                  {f.remembered ? (
                    <>
                      <span className="font-bold text-emerald-700">told to the agent</span>, source: {f.source || "unknown"}
                    </>
                  ) : (
                    "read from GitHub"
                  )}
                </p>
              </li>
            ))}
          </ul>
        )}
        {ordered.length > 16 && (
          <button type="button" onClick={() => setAllFacts((v) => !v)} className="mt-2 text-[13px] font-bold text-emerald-700 underline-offset-2 hover:underline">
            {allFacts ? "Show fewer" : `Show all ${ordered.length}`}
          </button>
        )}
      </div>

      <details className="rounded-lg border border-zinc-300 bg-white px-3 py-2">
        <summary className="cursor-pointer text-[13px] font-bold text-[#131316]">How each result was scored</summary>
        <div tabIndex={0} role="group" aria-label="Scores table" className="mt-2 overflow-x-auto">
          <table className="w-full min-w-[30rem] text-left font-mono text-[12px]">
            <thead className="text-zinc-500">
              <tr>
                <th scope="col" className="py-1 pr-3 font-bold">Node</th>
                <th scope="col" className="py-1 pr-3 text-right font-bold">Total</th>
                <th scope="col" className="py-1 pr-3 text-right font-bold">Vector</th>
                <th scope="col" className="py-1 pr-3 text-right font-bold">Graph</th>
                <th scope="col" className="py-1 text-right font-bold">Recency</th>
              </tr>
            </thead>
            <tbody>
              {trace.results.slice(0, 6).map((r) => (
                <tr key={r.id} className="border-t border-zinc-200 text-[#131316]">
                  <th scope="row" translate="no" className="max-w-[16rem] truncate py-1 pr-3 font-bold">{r.label ?? r.id}</th>
                  <td className="py-1 pr-3 text-right">{(r.score_total ?? 0).toFixed(3)}</td>
                  <td className="py-1 pr-3 text-right">{(r.score_vector ?? 0).toFixed(3)}</td>
                  <td className="py-1 pr-3 text-right">{(r.score_graph ?? 0).toFixed(3)}</td>
                  <td className="py-1 text-right">{(r.recency ?? 1).toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-2 text-[12px] text-zinc-600">
          total = (vector weight × vector + graph weight × graph) × recency. Recency is 1 for new or undated items and falls as they age.
        </p>
      </details>
    </div>
  );
}
