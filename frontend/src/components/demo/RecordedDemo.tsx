// The public /demo: real answers saved by demo/record_demo.py, so it needs no server.
import { useState } from "react";
import { Link } from "react-router-dom";
import { cn } from "@/lib/utils";
import { type IngestResult, type TraceResponse } from "@/lib/api";
import recording from "@/data/recordedDemo.json";
import { Answered, BTN, CHIP, GraphStats, Step } from "./parts";

type Saved = { question: string; answer: string; ms: number; trace: TraceResponse };
type SavedRepo = { graph: IngestResult; asked: Saved[]; fact: string; told: Saved[] };
const REPOS = recording.repos as unknown as SavedRepo[];
const RECORDED = new Intl.DateTimeFormat("en", { dateStyle: "long", timeZone: "UTC" }).format(new Date(recording.recorded));

function Questions({ saved }: { saved: Saved[] }) {
  const [picked, setPicked] = useState<Saved | null>(null);
  return (
    <div>
      <div className="flex flex-wrap gap-2">
        {saved.map((s) => (
          <button
            key={s.question}
            type="button"
            aria-pressed={picked === s}
            onClick={() => setPicked(s)}
            className={cn(CHIP, "min-h-10", picked === s && "border-[#131316] bg-[#C8F169] text-[#131316]")}
          >
            {s.question}
          </button>
        ))}
      </div>
      <div aria-live="polite">
        {picked && <Answered key={picked.question} trace={picked.trace} ms={picked.ms} answer={picked.answer} />}
      </div>
    </div>
  );
}

export function RecordedDemo() {
  const [repo, setRepo] = useState(REPOS[0]);
  const [told, setTold] = useState(false);
  const { graph } = repo;

  return (
    <div className="mt-8 space-y-6">
      <p className="text-sm leading-relaxed text-zinc-600">
        Recorded on {RECORDED} from real runs over frozen copies of these repositories. The answers are saved exactly as
        the model wrote them.
      </p>

      <Step n={1} title="Pick a repository" sub="Merged PRs, issues and commits become nodes. Who authored, reviewed, reported and touched what become typed edges.">
        <div className="flex flex-wrap gap-2">
          {REPOS.map((r) => (
            <button
              key={r.graph.repo}
              type="button"
              aria-pressed={r === repo}
              onClick={() => {
                setRepo(r);
                setTold(false);
              }}
              className={cn(CHIP, "min-h-10 font-mono", r === repo && "border-[#131316] bg-[#C8F169] text-[#131316]")}
            >
              {r.graph.repo}
            </button>
          ))}
        </div>
        <GraphStats graph={graph} />
      </Step>

      <Step n={2} title="Ask it" sub="A question about who or which follows the edges. A question asking to explain leans on text similarity. Each answer lists the facts it was written from.">
        <Questions key={graph.repo} saved={repo.asked} />
      </Step>

      <Step n={3} title="Tell it something GitHub doesn't know" sub="Who owns a file is not in GitHub. Store it as a fact, then ask a question that needs both the fact and the history. This fact is made up for the demo.">
        <p translate="no" className="break-words rounded-lg border border-zinc-300 bg-white px-2.5 py-2 font-mono text-[12px] font-bold text-[#131316]">
          {repo.fact}
        </p>
        <button type="button" disabled={told} onClick={() => setTold(true)} className={cn(BTN, "mt-3")}>
          {told ? "Remembered" : "Remember this"}
        </button>
        {told && (
          <div className="mt-6">
            <h3 className="mb-2 text-sm font-bold text-[#131316]">Now ask something that needs it</h3>
            <Questions key={graph.repo} saved={repo.told} />
          </div>
        )}
      </Step>

      <Step n={4} title="Ask about your own repository" sub="Install it in Claude Code, then ask your agent. It runs on your machine and needs no API key. You need uv installed.">
        <pre translate="no" tabIndex={0} className="overflow-x-auto rounded-lg bg-[#131316] p-3 font-mono text-[12px] leading-relaxed text-zinc-100">
{`claude plugin marketplace add Kcodess2807/graphsight
claude plugin install graphsight@graphsight`}
        </pre>
        <p className="mt-3 text-sm text-zinc-600">
          Using Cursor or another client?{" "}
          <a
            href="https://github.com/Kcodess2807/graphsight#use-it-in-claude-code-cursor-or-any-mcp-client"
            className="font-bold text-emerald-700 underline-offset-2 hover:underline"
          >
            Read the setup guide
          </a>
          . To see the tracing half,{" "}
          <Link to="/memory/preview" className="font-bold text-emerald-700 underline-offset-2 hover:underline">
            open the sample trace
          </Link>
          .
        </p>
      </Step>
    </div>
  );
}
