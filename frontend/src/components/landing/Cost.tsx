import { cn } from "@/lib/utils";
import { CARD, LIME, Reveal, SectionHead } from "./_shared";

// backend/eval/results/heldout-pytest.md: average prompt over 94 questions
const PASTED = 82713;
const GRAPHSIGHT = 10637;

const LEAKS = [
  { title: "Every session", body: "A new session doesn’t know who changed what, or why. It has to find out again." },
  { title: "Every developer", body: "What one person’s agent worked out this morning, the next one works out this afternoon." },
  { title: "Every wrong turn", body: "The decision was made in standup. The agent can’t find it, so it guesses, and you pay for the redo." },
];

function Row({ label, value, ours }: { label: string; value: number; ours?: boolean }) {
  return (
    <div>
      <dt className={cn("text-[14px] font-bold", ours ? "text-lime-300" : "text-zinc-300")}>{label}</dt>
      <dd className="mt-2 flex items-center gap-3">
        <span
          aria-hidden="true"
          className="h-10 rounded-md"
          style={{ width: `${(value / PASTED) * 72}%`, backgroundColor: ours ? LIME : "#52525B" }}
        />
        <span className={cn("font-display text-2xl font-bold sm:text-3xl", ours ? "text-lime-300" : "text-white")}>
          {value.toLocaleString("en-US")}
        </span>
      </dd>
    </div>
  );
}

export function Cost() {
  return (
    <section id="cost" className="mx-auto max-w-6xl px-5 py-20">
      <SectionHead
        title="Where the tokens go"
        sub="An agent can read your code. It can’t remember your project. So it searches for the same history again, and each search is on your bill."
      />
      <div className="mt-12 grid grid-cols-1 gap-5 md:grid-cols-3">
        {LEAKS.map((l, i) => (
          <Reveal key={l.title} delay={i * 0.07} className="h-full">
            <div className={cn(CARD, "h-full p-5")}>
              <h3 className="font-display text-xl font-bold text-[#131316]">{l.title}</h3>
              <p className="mt-2 text-[14px] leading-relaxed text-zinc-600">{l.body}</p>
            </div>
          </Reveal>
        ))}
      </div>

      <Reveal className="mt-5">
        <div className="grid gap-8 rounded-xl border border-[#131316] bg-[#131316] p-6 text-white shadow-[4px_5px_0_0_#C8F169] sm:p-8 lg:grid-cols-[1fr_1.4fr] lg:items-center">
          <div>
            <h3 className="font-display text-3xl font-bold leading-tight tracking-[-0.02em]">
              About one eighth of the tokens of pasting it all in
            </h3>
            <p className="mt-3 text-[14px] leading-relaxed text-zinc-300">
              Average prompt per question, 94 questions on pytest. Pasting everything got 91 right and
              Graphsight got 85.
            </p>
            <p className="mt-3 text-[14px] leading-relaxed text-zinc-300">
              Against an agent using <code>gh</code> and git, it read 58% fewer tokens and got 51 of 56 right;{" "}
              <code>gh</code> got 53. That was one private repo and one small model.{" "}
              <a
                href="https://github.com/Kcodess2807/graphsight/tree/main/backend/eval"
                target="_blank"
                rel="noreferrer"
                className="font-bold text-lime-300 underline underline-offset-2"
              >
                Read the eval
              </a>
            </p>
          </div>
          <dl className="space-y-6">
            <Row label="Pasting the whole history" value={PASTED} />
            <Row label="Graphsight" value={GRAPHSIGHT} ours />
          </dl>
        </div>
      </Reveal>

      <p className="mx-auto mt-6 max-w-3xl text-center text-[14px] leading-relaxed text-zinc-600">
        Gartner predicts AI coding will cost more than the average developer&rsquo;s salary by 2028. That is
        a global average of $2,000 a month.{" "}
        <a
          href="https://www.cio.com/article/4189149/ai-coding-token-costs-are-on-track-to-rival-human-payroll.html"
          target="_blank"
          rel="noreferrer"
          className="font-bold text-emerald-700 underline-offset-2 hover:underline"
        >
          CIO, June 2026
        </a>
      </p>
    </section>
  );
}
