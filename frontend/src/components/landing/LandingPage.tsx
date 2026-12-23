import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { motion } from "framer-motion";
import {
  Brain,
  Check,
  Coins,
  GitBranch,
  GitPullRequest,
  Github,
  HardDrive,
  MousePointer2,
  Pause,
  Play,
  Route,
  Star,
  Terminal,
  Zap,
} from "lucide-react";
import { LogoMark } from "@/components/Wordmark";
import { cn, ON_THIS_MACHINE } from "@/lib/utils";
import { FALLBACK_EMAIL, joinWaitlist, type WaitlistError } from "@/lib/waitlist";
import { BTN_PRIMARY, CARD, EMERALD, LIME, Reveal, SectionHead } from "./_shared";
import { Cost } from "./Cost";
import { HowItWorks } from "./HowItWorks";
import { MemoryKinds, MemoryLedger, Results } from "./MemorySections";
import { TraceXray } from "./TraceXray";

// one-line rebrand if the product name changes
const BRAND = "Graphsight";
const INSTALL = "uv tool install --python 3.12 graphsight-memory";

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

// defined once: an inline ref would grab focus again on every render
const focusOnMount = (el: HTMLElement | null) => el?.focus({ preventScroll: true });

function WaitlistForm({ inputId, center }: { inputId: string; center?: boolean }) {
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [offerMailto, setOfferMailto] = useState(false);
  const [sending, setSending] = useState(false);
  const [done, setDone] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (sending) return;
    const value = email.trim();
    if (!EMAIL_RE.test(value)) {
      setError("Enter an email address like you@company.com.");
      setOfferMailto(false);
      inputRef.current?.focus();
      return;
    }
    setError(null);
    setOfferMailto(false);
    setSending(true);
    try {
      await joinWaitlist(value, inputId);
      setDone(true);
    } catch (err) {
      // keep the address in the field so a retry costs nothing
      const failure = err as WaitlistError;
      setError(failure?.message ?? "Signup failed. Try again.");
      setOfferMailto(Boolean(failure?.unconfigured) && Boolean(FALLBACK_EMAIL));
      inputRef.current?.focus();
    } finally {
      setSending(false);
    }
  };

  if (done) {
    return (
      // the form is gone, so focus moves here and the message is read out
      <div
        ref={focusOnMount}
        tabIndex={-1}
        className={cn("flex items-center gap-2 py-2.5 outline-none text-sm text-zinc-700", center && "justify-center")}
      >
        <motion.span
          initial={{ opacity: 0, scale: 0.85 }}
          animate={{ opacity: 1, scale: 1 }}
          transition={{ duration: 0.35, ease: [0.16, 1, 0.3, 1] }}
          className="flex items-center gap-2 font-medium"
        >
          <span className="flex h-[18px] w-[18px] items-center justify-center rounded-full bg-emerald-500">
            <Check aria-hidden="true" className="h-3 w-3 text-white" strokeWidth={2.5} />
          </span>
          Done. We’ll email you if a hosted version ships.
        </motion.span>
      </div>
    );
  }

  return (
    <div className={cn("w-full max-w-md", center && "mx-auto")}>
      <form onSubmit={submit} noValidate className="flex flex-col gap-2.5 sm:flex-row">
        <label htmlFor={inputId} className="sr-only">
          Work email
        </label>
        <input
          id={inputId}
          ref={inputRef}
          type="email"
          name="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          placeholder="you@company.com"
          autoComplete="email"
          spellCheck={false}
          readOnly={sending}
          aria-invalid={error ? true : undefined}
          aria-describedby={`${inputId}-error`}
          className={cn(
            "w-full flex-1 rounded-lg border border-[#131316] bg-white px-3.5 py-2.5 text-base text-[#131316] sm:text-sm",
            "placeholder:text-zinc-500 transition-shadow duration-150",
            "focus:outline-none focus:shadow-[3px_4px_0_0_#059669]",
            sending && "opacity-60"
          )}
        />
        <button
          type="submit"
          disabled={sending}
          className={cn(
            BTN_PRIMARY,
            "shrink-0 px-4 py-2.5 text-sm shadow-[3px_4px_0_0_#C8F169]",
            sending && "cursor-wait opacity-70"
          )}
        >
          {sending ? "Adding you…" : "Notify me"}
        </button>
      </form>
      <div id={`${inputId}-error`} aria-live="polite" className="mt-2 text-[13px] font-medium text-red-600">
        {error}
        {offerMailto && FALLBACK_EMAIL && (
          <>
            {" "}
            <a
              href={`mailto:${FALLBACK_EMAIL}?subject=${encodeURIComponent(
                `${BRAND} waitlist`
              )}&body=${encodeURIComponent(email.trim())}`}
              className="underline underline-offset-2 hover:text-red-600"
            >
              Email us instead
            </a>
            .
          </>
        )}
      </div>
      <p className={cn("mt-2 text-xs text-zinc-500", center && "text-center")}>
        Only about team plans · Unsubscribe anytime
      </p>
    </div>
  );
}

/* copyable shell command, terminal-styled */
function CopyCommand({ command, compact }: { command: string; compact?: boolean }) {
  const [status, setStatus] = useState<"copy" | "copied" | "copy failed">("copy");
  const copy = useCallback(() => {
    const flash = (next: "copied" | "copy failed") => {
      setStatus(next);
      window.setTimeout(() => setStatus("copy"), 1600);
    };
    // clipboard is missing on plain http, and the user can deny it
    (navigator.clipboard?.writeText(command) ?? Promise.reject()).then(
      () => flash("copied"),
      () => flash("copy failed")
    );
  }, [command]);
  return (
    <>
      <button
        type="button"
        onClick={copy}
        className={cn(
          "group flex w-full items-center justify-between gap-3 rounded-lg border border-zinc-700 bg-[#131316] text-left font-mono text-zinc-100 transition-colors duration-150 hover:border-zinc-500",
          compact ? "px-3.5 py-2 text-[12.5px]" : "px-4 py-3 text-[13px]"
        )}
      >
        {/* min-w-0 lets the flex child shrink; wrapping keeps the command readable on phones */}
        <span className="min-w-0 flex-1 break-words">
          <span className="text-zinc-400">$ </span>
          {command}
        </span>
        <span className="shrink-0 text-[12px] font-bold uppercase tracking-wide text-zinc-400 transition-colors duration-150 group-hover:text-lime-300">
          {status}
        </span>
      </button>
      <span role="status" className="sr-only">
        {status === "copy" ? "" : status}
      </span>
    </>
  );
}

/* ═══════════════════════ hero ════════════════════════════════════ */

/* floating hard-shadow sticker, rotation on the wrapper so the bob
   animation's translate doesn't overwrite it */
function Sticker({
  className,
  delay = 0,
  children,
}: {
  className: string;
  delay?: number;
  children: ReactNode;
}) {
  return (
    <div className={cn("absolute", className)}>
      <div className="lp2-float" style={{ animationDelay: `${delay}s` }}>
        {children}
      </div>
    </div>
  );
}

function Hero() {
  return (
    <section className="relative overflow-hidden">
      <div className="lp2-dots-light pointer-events-none absolute inset-0" aria-hidden="true" />

      <div className="relative mx-auto max-w-6xl px-5 pb-20 pt-28 sm:pt-32">
        {/* side stickers — the product, scattered like desk notes (lg+) */}
        <div className="pointer-events-none absolute inset-0 hidden lg:block" aria-hidden="true">
          <Sticker className="left-4 top-24 -rotate-6 xl:left-10">
            <div className="flex items-center gap-2.5 rounded-xl border border-[#131316] bg-white px-3.5 py-2.5 shadow-[3px_4px_0_0_#131316]">
              <Brain aria-hidden="true" className="h-4 w-4 text-emerald-700" strokeWidth={2.25} />
              <div className="leading-tight">
                <p className="text-[12.5px] font-bold text-[#131316]">OWNED_BY billing team</p>
                <p className="text-[12px] text-zinc-500">remembered, source: reorg-memo</p>
              </div>
            </div>
          </Sticker>

          <Sticker className="bottom-32 left-16 rotate-3 xl:left-24" delay={0.8}>
            <svg width="44" height="44" viewBox="0 0 24 24" aria-hidden="true">
              <path
                d="M12 2l2.5 7L22 12l-7.5 3L12 22l-2.5-7L2 12l7.5-3z"
                fill={LIME}
                stroke="#131316"
                strokeWidth="1.25"
                strokeLinejoin="round"
              />
            </svg>
          </Sticker>

          <Sticker className="right-4 top-24 rotate-6 xl:right-10" delay={0.4}>
            <span
              className="flex items-center gap-1.5 rounded-full border border-[#131316] px-3.5 py-2 text-[13px] font-bold text-[#131316] shadow-[3px_4px_0_0_#131316]"
              style={{ backgroundColor: LIME }}
            >
              <Zap aria-hidden="true" className="h-4 w-4" strokeWidth={2.5} />
              a source on every fact
            </span>
          </Sticker>

          <Sticker className="bottom-28 right-8 -rotate-3 xl:right-16" delay={1.2}>
            <div className="rounded-xl border border-[#131316] bg-white px-3.5 py-2.5 leading-tight shadow-[3px_4px_0_0_#131316]">
              <p className="text-[12px] font-bold text-zinc-500 line-through">OWNED_BY payments team</p>
              <p className="mt-0.5 text-[12px] text-zinc-500">ended, kept as history</p>
            </div>
          </Sticker>
        </div>

        {/* centered copy */}
        <div className="relative mx-auto max-w-3xl text-center">
          <Reveal>
            <span className="inline-flex items-center gap-2 rounded-full border border-[#131316] bg-white py-1 pl-1.5 pr-3.5 text-[13px] font-medium text-zinc-700 shadow-[2px_3px_0_0_#131316]">
              <span
                className="shrink-0 rounded-full px-2 py-0.5 text-[12px] font-bold text-[#131316]"
                style={{ backgroundColor: LIME }}
              >
                FOR TEAMS
              </span>
              Works in Claude Code, Cursor and any MCP client
            </span>
          </Reveal>

          <Reveal delay={0.06}>
            <h1 className="mt-7 font-display text-[clamp(2.5rem,6vw,4.25rem)] font-bold leading-[1.06] tracking-[-0.02em] text-[#131316]">
              Your AI agents are{" "}
              <span className="inline-block -rotate-1 rounded-xl px-3" style={{ backgroundColor: LIME }}>
                burning tokens
              </span>
            </h1>
          </Reveal>

          <Reveal delay={0.12}>
            <p className="mx-auto mt-6 max-w-xl text-[16px] leading-[1.65] text-zinc-600">
              Each session starts with no memory of your project, so it goes looking again and you
              pay again. {BRAND} is the memory layer: your PRs, reviews, issues, tickets and team
              decisions in one graph your agent can ask.
            </p>
          </Reveal>

          <Reveal delay={0.18} className="mx-auto mt-9 flex max-w-lg flex-col items-center gap-3">
            <div className="w-full">
              <CopyCommand command={INSTALL} />
            </div>
            <p className="text-[13px] font-medium text-zinc-500">
              Free and open source · runs on your own machines ·{" "}
              <Link to="/demo" className="font-bold text-emerald-700 underline-offset-2 hover:underline">
                see it on a real repo
              </Link>
            </p>
          </Reveal>
        </div>
      </div>
    </section>
  );
}

/* ══════════ tilted logo marquee (two rows, opposite drift) ═══════ */

const MARQUEE_ITEMS = [
  { icon: Route, label: "LangGraph" },
  { icon: Brain, label: "LangChain" },
  { icon: Github, label: "GitHub" },
  { icon: GitBranch, label: "MCP" },
  { icon: Terminal, label: "Claude Code" },
  { icon: MousePointer2, label: "Cursor" },
];

function MarqueeRow({ reverse }: { reverse?: boolean }) {
  // items duplicated once so the -50% translate loops seamlessly
  const items = [...MARQUEE_ITEMS, ...MARQUEE_ITEMS, ...MARQUEE_ITEMS, ...MARQUEE_ITEMS];
  return (
    <div className={cn("flex w-max items-center gap-10 py-3.5 pr-10", "lp2-marquee", reverse && "lp2-marquee-rev")}>
      {items.map((item, i) => (
        <span key={`${item.label}-${i}`} className="flex shrink-0 items-center gap-2.5">
          <item.icon aria-hidden="true" className="h-5 w-5 text-[#131316]" strokeWidth={2.25} />
          <span className="text-lg font-bold uppercase tracking-tight text-[#131316]">
            {item.label}
          </span>
        </span>
      ))}
    </div>
  );
}

function Marquee({ paused, onToggle }: { paused: boolean; onToggle: () => void }) {
  // both bars tilt as one block so they stay parallel; -mx-12 clips their ends off-screen
  return (
    <section className="relative overflow-hidden py-12" aria-label="Works with">
      {/* looping motion past 5s needs a way to stop it (WCAG 2.2.2) */}
      <button
        type="button"
        onClick={onToggle}
        className="absolute right-5 top-1 z-10 flex items-center gap-1.5 rounded-lg border border-[#131316] bg-white px-2.5 py-1 text-xs font-bold text-[#131316] motion-reduce:hidden"
      >
        {paused ? <Play aria-hidden="true" className="h-3 w-3" /> : <Pause aria-hidden="true" className="h-3 w-3" />}
        {paused ? "Play motion" : "Pause motion"}
      </button>
      <p className="sr-only">{MARQUEE_ITEMS.map((m) => m.label).join(", ")}</p>
      <div aria-hidden="true" className="-mx-12 -rotate-2 space-y-3">
        <div className="overflow-hidden border-y border-[#131316] bg-white">
          <MarqueeRow />
        </div>
        <div className="overflow-hidden border-y border-[#131316] bg-white">
          <MarqueeRow reverse />
        </div>
      </div>
    </section>
  );
}

/* ═══════════════ code showcase (kept element) ════════════════════ */

// each snippet matches a real entry point: episodes.py, memory.py, mcp_server.py
const USE_CASE_ITEMS = [
  {
    title: "In a LangGraph agent",
    body: "Recall past successful runs as evidence. On PyPI today.",
    file: "agent.py",
    code: `from graphsight_langgraph import EpisodeRetriever, capture

# past runs come back like any other retrieved evidence
episodes = EpisodeRetriever(k=3, dir=".graphsight")
docs = episodes.invoke("who owns checkout-service?")

# label this run so a later one can recall it
capture(tracer, query=question, answer=answer,
        outcome="success")`,
  },
  {
    title: "From plain text",
    body: "Hand it a message. It extracts the facts and stores them. Needs a model key.",
    file: "learn.py",
    code: `from graphsight_memory import Memory

memory = Memory("team.lbug")

# an LLM pulls the facts out, then each one is remembered
memory.learn(
    "Ownership of checkout-service moved to the billing team.",
    source="reorg-memo",
)
# -> checkout-service OWNED_BY billing team (replaced 1)`,
  },
  {
    title: "From any MCP client",
    body: "One install. Your agent gets these four tools.",
    file: "mcp tools",
    code: `recall("who owns checkout-service?")

remember("checkout-service", "OWNED_BY", "billing team",
         source="reorg-memo", replace=True)
retract("checkout-service", "OWNED_BY")

# tickets, messages or docs from another system
add_records(source="jira", records=[...])`,
  },
];

function CodeShowcase() {
  const [active, setActive] = useState(0);
  return (
    <section className="mx-auto max-w-6xl px-5 py-16">
      <SectionHead
        title="Three ways in"
        sub="The same store, reached from an agent framework, from Python, or from an MCP client."
      />
      <Reveal className="mt-10">
        <div className={cn(CARD, "grid grid-cols-1 overflow-hidden shadow-[5px_6px_0_0_#131316] md:grid-cols-[320px_1fr]")}>
          {/* use-case list */}
          <div className="space-y-2 border-[#131316] bg-[#FAFAFB] p-4 md:border-r">
            {USE_CASE_ITEMS.map((item, i) => (
              <button
                key={item.title}
                type="button"
                onClick={() => setActive(i)}
                aria-pressed={i === active}
                className={cn(
                  "block w-full rounded-lg border p-3.5 text-left transition-[background-color,border-color,box-shadow] duration-150",
                  "focus-visible:outline focus-visible:outline-2 focus-visible:outline-emerald-600 focus-visible:outline-offset-2",
                  i === active
                    ? "border-emerald-600 bg-emerald-50 shadow-[2px_3px_0_0_#059669]"
                    : "border-transparent hover:border-zinc-300 hover:bg-white"
                )}
              >
                <p className="text-[13.5px] font-bold text-[#131316]">{item.title}</p>
                <p className="mt-1 text-[14px] leading-relaxed text-zinc-600">{item.body}</p>
              </button>
            ))}
          </div>

          {/* dark terminal — stays dark for contrast */}
          <div className="overflow-x-auto bg-[#0E0E10] p-5 font-mono text-[12.5px] leading-[1.85]">
            <div className="mb-3 flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-[#FF5F57]" />
              <span className="h-2.5 w-2.5 rounded-full bg-[#FEBC2E]" />
              <span className="h-2.5 w-2.5 rounded-full bg-[#28C840]" />
              <span className="ml-2 text-[12px] text-zinc-400">{USE_CASE_ITEMS[active].file}</span>
            </div>
            <pre translate="no" className="whitespace-pre-wrap break-words text-zinc-200">{USE_CASE_ITEMS[active].code}</pre>
          </div>
        </div>
      </Reveal>
    </section>
  );
}

/* ════════ benefits — inspo layout: integrate + collab + grid ═════ */

const INTEGRATION_TILES = [
  { icon: Github, bg: "#131316" },
  { icon: Zap, bg: "#10B981" },
  { icon: Route, bg: "#0EA5E9" },
  { icon: GitBranch, bg: "#F97316" },
  { icon: Terminal, bg: "#EC4899" },
];

function IntegrateCard() {
  return (
    <div className={cn(CARD, "flex h-full flex-col overflow-hidden")}>
      <div className="p-6 pb-4">
        <h3 className="font-display text-xl font-bold text-[#131316]">Fits the stack you have</h3>
        <p className="mt-2 max-w-lg text-[14px] leading-relaxed text-zinc-600">
          Any LangGraph agent today, or build a trace by hand from your own
          retrieval loop. GitHub feeds the graph, and MCP clients can query it.
        </p>
      </div>
      <div className="mt-auto grid grid-cols-3 border-t border-[#131316] sm:grid-cols-6">
        {INTEGRATION_TILES.map((t, i) => (
          <div
            key={i}
            className={cn(
              "flex h-20 items-center justify-center border-[#131316]",
              i > 0 && "border-l max-sm:[&:nth-child(4)]:border-l-0 max-sm:[&:nth-child(-n+3)]:border-b"
            )}
            style={{ backgroundColor: t.bg }}
          >
            <t.icon aria-hidden="true" className="h-6 w-6 text-white" strokeWidth={2} />
          </div>
        ))}
        <div className="flex h-20 items-center justify-center border-l border-[#131316] bg-white">
          <p className="px-2 text-center text-[12px] font-bold text-[#131316]">every MCP client</p>
        </div>
      </div>
    </div>
  );
}

function CollabCard() {
  const cursors = [
    { name: "Run A", x: "14%", y: "18%", tint: "text-sky-500", chip: "border-sky-300 bg-sky-50" },
    { name: "Run B", x: "66%", y: "12%", tint: "text-emerald-500", chip: "border-emerald-300 bg-emerald-50" },
    { name: "Run C", x: "58%", y: "62%", tint: "text-orange-500", chip: "border-orange-300 bg-orange-50" },
  ];
  return (
    <div className={cn(CARD, "flex h-full flex-col overflow-hidden")}>
      <div className="relative h-44 border-b border-[#131316] bg-[#FAFAFB]">
        {/* center trace node */}
        <span className="absolute left-1/2 top-1/2 flex -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-xl border border-[#131316] bg-white p-2.5 shadow-[2px_3px_0_0_#131316]">
          <GitPullRequest aria-hidden="true" className="h-5 w-5 text-[#131316]" strokeWidth={2} />
        </span>
        {cursors.map((c) => (
          <span key={c.name} className="absolute" style={{ left: c.x, top: c.y }}>
            <MousePointer2 aria-hidden="true" className={cn("h-4 w-4", c.tint)} fill="currentColor" strokeWidth={1} />
            <span
              className={cn(
                "ml-3 mt-0.5 inline-block rounded-md border px-1.5 py-0.5 text-[12px] font-bold text-[#131316]",
                c.chip
              )}
            >
              {c.name}
            </span>
          </span>
        ))}
      </div>
      <div className="p-6">
        <h3 className="font-display text-xl font-bold text-[#131316]">Compare any two runs</h3>
        <p className="mt-2 text-[14px] leading-relaxed text-zinc-600">
          Every capture lands in <code>.graphsight/</code>. Tick two runs to see what
          retrieval added, dropped, or rescored.
        </p>
      </div>
    </div>
  );
}

const BENEFITS = [
  { icon: Brain, tint: "text-emerald-500", title: "Facts, not chat logs", body: "Memory is stored as subject, relation, object. It can be queried, replaced and ended." },
  { icon: GitBranch, tint: "text-sky-500", title: "Provenance on every fact", body: "Each fact names its source, and the model is told which facts were remembered." },
  { icon: HardDrive, tint: "text-orange-500", title: "Local by default", body: "One file holds the graph and the vectors. No server to run, nothing to sync." },
  { icon: Github, tint: "text-pink-500", title: "Source facts are protected", body: "An agent can’t overwrite or forget what was read from GitHub." },
  { icon: Route, tint: "text-teal-500", title: "Traced recall", body: "Every answer ships the path and the scores that produced it." },
  { icon: Coins, tint: "text-amber-500", title: "Retrieved vs used", body: "See which memories the answer used, and which it ignored." },
];

function Benefits() {
  return (
    <section className="border-y border-zinc-200 bg-[#FAFAFB]">
      <div className="mx-auto max-w-6xl px-5 py-20">
        <SectionHead
          title="Memory you can inspect"
          sub="A memory you can’t see into is a liability. Every recall here leaves a trace you can open."
        />

        {/* row 1: wide integrate card + tall collab card */}
        <div className="mt-12 grid grid-cols-1 gap-5 lg:grid-cols-3">
          <Reveal className="lg:col-span-2">
            <IntegrateCard />
          </Reveal>
          <Reveal delay={0.07}>
            <CollabCard />
          </Reveal>
        </div>

        {/* row 2: small benefit cards, colored icons */}
        <div className="mt-5 grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {BENEFITS.map((b, i) => (
            <Reveal key={b.title} delay={(i % 3) * 0.06} className="h-full">
              <div className={cn(CARD, "h-full p-5")}>
                <b.icon aria-hidden="true" className={cn("h-6 w-6", b.tint)} strokeWidth={2.25} />
                <h3 className="mt-3 text-[16px] font-bold text-[#131316]">{b.title}</h3>
                <p className="mt-1.5 text-[14px] leading-relaxed text-zinc-600">{b.body}</p>
              </div>
            </Reveal>
          ))}
        </div>
      </div>
    </section>
  );
}

/* ═══════════════════════ final CTA ═══════════════════════════════ */

function FinalCta() {
  return (
    <section className="border-t border-zinc-200 bg-white">
      <div className="mx-auto max-w-2xl px-5 py-20 text-center">
        <Reveal>
          <span className="mx-auto flex h-11 w-11 items-center justify-center rounded-xl bg-[#131316] shadow-[2px_3px_0_0_#C8F169]">
            <Terminal aria-hidden="true" className="h-5 w-5 text-white" strokeWidth={2} />
          </span>
          <h2 className="mt-5 font-display text-3xl font-bold tracking-[-0.02em] text-[#131316] sm:text-4xl">
            Rolling it out to a team?
          </h2>
          <p className="mx-auto mt-3 max-w-md text-[15px] leading-relaxed text-zinc-600">
            Everything here is free to run yourselves today. A hosted version for teams
            doesn&rsquo;t exist yet. Leave your email if you&rsquo;d want one, and we&rsquo;ll write when it does.
          </p>
        </Reveal>
        <Reveal delay={0.08} className="mt-8 flex justify-center">
          <WaitlistForm inputId="email-cta" center />
        </Reveal>
      </div>
    </section>
  );
}

/* ══════════ install — the pip packages, available today ══════════ */

const PACKAGES = [
  {
    name: "graphsight-memory",
    desc: "The memory. An MCP server and a Python library, with one file per repo on your disk.",
    href: "https://pypi.org/project/graphsight-memory/",
  },
  {
    name: "graphsight",
    desc: "The viewer. Opens any trace as an interactive graph, so you can see what your agent retrieved and what it used.",
    href: "https://pypi.org/project/graphsight/",
  },
  {
    name: "graphsight-langgraph",
    desc: "The tracer. One callback handler records every retriever call, score and path in a LangGraph agent.",
    href: "https://pypi.org/project/graphsight-langgraph/",
  },
];

const MCP_CONFIG = `{ "mcpServers": { "graphsight": {
  "command": "graphsight-mcp", "args": ["owner/name"]
} } }`;

function Install() {
  return (
    <section id="install" className="border-t border-zinc-200 bg-white">
      <div className="mx-auto max-w-6xl px-5 py-20 sm:py-24">
        <SectionHead
          title="Give your agent a memory in two commands"
          sub="Logged in to GitHub, it reads your last 200 PRs and issues and links them. The first run takes a minute or so on a small repo and several on a busy one."
        />

        <div className="mt-12 grid items-start gap-6 lg:grid-cols-[1.2fr_1fr]">
          {/* terminal walkthrough — min-w-0 lets the grid track shrink below the
              commands' min-content width so they truncate instead of overflowing */}
          <Reveal className="min-w-0">
            <div className="rounded-xl border border-[#131316] bg-[#131316] p-4 shadow-[4px_5px_0_0_#C8F169] sm:p-5">
              <div className="mb-4 flex items-center gap-1.5" aria-hidden="true">
                <span className="h-2.5 w-2.5 rounded-full bg-red-400" />
                <span className="h-2.5 w-2.5 rounded-full bg-amber-400" />
                <span className="h-2.5 w-2.5 rounded-full bg-emerald-400" />
              </div>
              <div className="flex flex-col gap-3">
                <p className="font-mono text-[12px] font-bold text-zinc-300">Claude Code</p>
                <CopyCommand command="claude plugin marketplace add Kcodess2807/graphsight" />
                <CopyCommand command="claude plugin install graphsight@graphsight" />
                <p className="mt-1 font-mono text-[12px] font-bold text-zinc-300">Cursor and other MCP clients</p>
                <CopyCommand command={INSTALL} />
                <pre translate="no" className="whitespace-pre-wrap break-words rounded-lg border border-zinc-700 px-4 py-3 font-mono text-[12.5px] leading-relaxed text-zinc-200">
                  {MCP_CONFIG}
                </pre>
              </div>
              <p className="mt-4 text-[12.5px] leading-relaxed text-zinc-400">
                You need uv. Then ask your agent who changed a file lately, and who reviewed it.
              </p>
            </div>
          </Reveal>

          {/* package cards */}
          <div className="flex flex-col gap-4">
            {PACKAGES.map((pkg, i) => (
              <Reveal key={pkg.name} delay={0.06 * (i + 1)}>
                <a
                  href={pkg.href}
                  target="_blank"
                  rel="noreferrer"
                  className={cn(
                    CARD,
                    "block p-5 transition-transform duration-150 hover:-translate-y-0.5"
                  )}
                >
                  <p className="flex items-center justify-between font-mono text-[14px] font-bold text-[#131316]">
                    {pkg.name}
                    <span
                      className="rounded-full px-2 py-0.5 text-[12px] font-bold"
                      style={{ backgroundColor: LIME }}
                    >
                      PyPI
                    </span>
                  </p>
                  <p className="mt-2 text-[14px] leading-relaxed text-zinc-600">{pkg.desc}</p>
                </a>
              </Reveal>
            ))}
            <Reveal delay={0.2}>
              <a
                href="https://github.com/Kcodess2807/graphsight"
                target="_blank"
                rel="noreferrer"
                className="flex items-center justify-center gap-2 rounded-lg border border-[#131316] bg-white px-4 py-3 text-sm font-semibold text-[#131316] shadow-[2px_3px_0_0_#131316] transition-transform duration-150 hover:-translate-y-0.5"
              >
                <Github aria-hidden="true" className="h-4 w-4" strokeWidth={2.25} />
                Star it on GitHub
              </a>
            </Reveal>
          </div>
        </div>
      </div>
    </section>
  );
}

/* ═══════════════════════ page ════════════════════════════════════ */

function StarLink() {
  const [stars, setStars] = useState<number | null>(null);

  useEffect(() => {
    if (ON_THIS_MACHINE) return;
    // without a count the button still works, so a failure needs no message
    fetch("https://api.github.com/repos/Kcodess2807/graphsight")
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => typeof d?.stargazers_count === "number" && setStars(d.stargazers_count))
      .catch(() => {});
  }, []);

  const count = stars === null ? "" : Intl.NumberFormat("en", { notation: "compact" }).format(stars);

  return (
    <a
      href="https://github.com/Kcodess2807/graphsight"
      target="_blank"
      rel="noreferrer"
      aria-label={`Star${count && ` ${count}`} on GitHub`}
      className="flex items-center gap-1.5 whitespace-nowrap rounded-lg border max-[359px]:hidden border-zinc-300 bg-white px-3 py-1.5 text-sm font-semibold text-[#131316] transition-colors duration-150 hover:border-[#131316]"
    >
      <Star aria-hidden="true" className="h-4 w-4 fill-[#C8F169]" strokeWidth={2} />
      <span className="max-[399px]:hidden">Star</span>{" "}
      {count && (
        <span className="border-zinc-300 tabular-nums min-[400px]:border-l min-[400px]:pl-1.5">
          {count}
        </span>
      )}
    </a>
  );
}

export function LandingPage() {
  const [scrolled, setScrolled] = useState(false);
  const [paused, setPaused] = useState(false);

  useEffect(() => {
    document.title = `${BRAND} · Stop burning tokens on context your agent already found`;
    const onScroll = () => setScrolled(window.scrollY > 24);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  return (
    <div
      data-motion={paused ? "paused" : undefined}
      className="min-h-dvh overflow-x-hidden bg-white font-sans text-zinc-700 antialiased [letter-spacing:-0.011em]"
    >
      {/* ── nav ────────────────────────────────────────────────── */}
      <nav
        aria-label="Main"
        className={cn(
          "fixed inset-x-0 top-0 z-50 h-16 border-b transition-colors duration-200",
          scrolled ? "border-zinc-200 bg-white/95 backdrop-blur-sm" : "border-transparent"
        )}
      >
        <div className="mx-auto flex h-full max-w-6xl items-center justify-between px-5">
          <span className="flex items-center gap-2">
            <LogoMark />
            <span className="text-[16px] font-bold tracking-tight text-[#131316]">{BRAND}</span>
          </span>
          <div className="flex items-center gap-2">
            <Link
              to="/demo"
              className="whitespace-nowrap rounded-lg px-3 max-[479px]:hidden py-1.5 text-sm font-semibold text-zinc-600 transition-colors duration-150 hover:bg-zinc-100 hover:text-[#131316]"
            >
              Try it
            </Link>
            <Link
              to="/memory/preview"
              className="hidden rounded-lg px-3 sm:block py-1.5 text-sm font-semibold text-zinc-600 transition-colors duration-150 hover:bg-zinc-100 hover:text-[#131316]"
            >
              Sample trace
            </Link>
            <a
              href="https://pypi.org/project/graphsight/"
              target="_blank"
              rel="noreferrer"
              className="hidden rounded-lg px-3 py-1.5 text-sm font-semibold text-zinc-600 transition-colors duration-150 hover:bg-zinc-100 hover:text-[#131316] sm:block"
            >
              PyPI
            </a>
            <StarLink />
            <a
              href="#install"
              className={cn(BTN_PRIMARY, "whitespace-nowrap px-4 py-2 text-sm shadow-[2px_3px_0_0_#C8F169]")}
            >
              Get started
            </a>
          </div>
        </div>
      </nav>

      <main tabIndex={-1} className="outline-none">
        <Hero />
        <Marquee paused={paused} onToggle={() => setPaused((v) => !v)} />
        <Cost />
        <Install />
        <MemoryLedger />
        <Results />
        <TraceXray />
        <MemoryKinds />
        <CodeShowcase />
        <HowItWorks />
        <Benefits />
        <FinalCta />
      </main>

      {/* ── footer ─────────────────────────────────────────────── */}
      <footer className="border-t border-zinc-200 bg-white">
        <div className="mx-auto flex max-w-6xl flex-col items-center justify-between gap-3 px-5 py-7 sm:flex-row">
          <span className="flex items-center gap-2">
            <LogoMark className="h-5 w-5" />
            <span className="text-sm font-bold text-[#131316]">{BRAND}</span>
            <span className="text-xs text-zinc-500">© 2026</span>
          </span>
          <p className="flex flex-wrap items-center justify-center gap-x-4 text-[13px] font-medium text-zinc-500 [&>a]:py-1.5">
            <Link to="/memory/preview" className="transition-colors duration-150 hover:text-[#131316]">
              Sample trace
            </Link>
            <Link to="/docs/concepts" className="transition-colors duration-150 hover:text-[#131316]">
              How it works
            </Link>
            <a
              href="https://pypi.org/project/graphsight/"
              target="_blank"
              rel="noreferrer"
              className="transition-colors duration-150 hover:text-[#131316]"
            >
              PyPI
            </a>
            <a
              href="https://github.com/Kcodess2807/graphsight"
              target="_blank"
              rel="noreferrer"
              className="transition-colors duration-150 hover:text-[#131316]"
            >
              GitHub
            </a>
            <a href="https://github.com/Kcodess2807/graphsight/issues" target="_blank" rel="noreferrer" className="transition-colors duration-150 hover:text-[#131316]">
              Report an issue
            </a>
          </p>
        </div>
      </footer>
    </div>
  );
}
