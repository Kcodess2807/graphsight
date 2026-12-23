import { useCallback, useEffect, useRef, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { Check, Copy, Crosshair, ExternalLink, X } from "lucide-react";
import { entityStyle, formatAge } from "./entityTheme";
import { cn } from "@/lib/utils";
import type { TraceNode } from "@/types/trace";

interface InspectorPanelProps {
  node: TraceNode | null;
  onClose: () => void;
  // re-centers the canvas camera on this node
  onCenter: (id: string) => void;
}

/**
 * Floating glass inspector. Positioned absolutely over the canvas (right edge)
 * so the graph stays visible through the blur — mount it inside the canvas
 * area's relative container, after GraphCanvas.
 */
export function InspectorPanel({ node, onClose, onCenter }: InspectorPanelProps) {
  return (
    <AnimatePresence>
      {node && <InspectorContent key={node.id} node={node} onClose={onClose} onCenter={onCenter} />}
    </AnimatePresence>
  );
}

function InspectorContent({
  node,
  onClose,
  onCenter,
}: {
  node: TraceNode;
  onClose: () => void;
  onCenter: (id: string) => void;
}) {
  const style = entityStyle(node.type);
  const Icon = style.icon;
  const age = formatAge(node.meta?.ageDays);
  // sourceUrl comes from trace JSON, so only web links become hrefs
  const sourceUrl = /^https?:\/\//i.test(node.meta?.sourceUrl ?? "") ? node.meta?.sourceUrl : undefined;
  const panel = useRef<HTMLElement>(null);

  // keyboard users land in the panel they just opened
  useEffect(() => panel.current?.focus({ preventScroll: true }), []);

  return (
    <motion.aside
      ref={panel}
      tabIndex={-1}
      aria-label={`Details for ${node.label}`}
      initial={{ x: 40, opacity: 0 }}
      animate={{ x: 0, opacity: 1 }}
      exit={{ x: 40, opacity: 0, transition: { duration: 0.15 } }}
      transition={{ duration: 0.3, ease: [0.16, 1, 0.3, 1] }}
      className={cn(
        "absolute inset-y-4 right-4 z-30 flex w-[380px] max-w-[calc(100%-2rem)] flex-col",
        "rounded-2xl border border-[#131316] bg-white shadow-[6px_7px_0_0_#131316] outline-none"
      )}
    >
      {/* header */}
      <div className="flex items-start gap-3 border-b border-[#131316] p-4">
        <span
          className={cn(
            "flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border",
            style.well
          )}
        >
          <Icon aria-hidden="true" className={cn("h-4.5 w-4.5", style.glyph)} />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="break-words text-sm font-bold text-[#131316]">
            {node.label}
          </h2>
          <p className="mt-0.5 font-mono text-[12px] uppercase tracking-widest text-zinc-500">
            {style.label} · <span className="break-all normal-case">{node.id}</span>
          </p>
        </div>
        <div className="flex shrink-0 gap-1">
          <IconButton label="Center in graph" onClick={() => onCenter(node.id)}>
            <Crosshair aria-hidden="true" className="h-3.5 w-3.5" />
          </IconButton>
          <IconButton label="Close inspector" onClick={onClose}>
            <X aria-hidden="true" className="h-3.5 w-3.5" />
          </IconButton>
        </div>
      </div>

      {/* body */}
      <div className="scrollbar-thin min-h-0 flex-1 space-y-4 overflow-y-auto overscroll-contain p-4">
        {node.meta?.subtitle && (
          <p className="text-[13px] leading-relaxed text-zinc-700">
            {node.meta.subtitle}
          </p>
        )}

        {/* retrieval scores */}
        {(node.score != null || node.similarity != null) && (
          <section>
            <InspectorLabel>Retrieval</InspectorLabel>
            <dl className="mt-2 space-y-1.5">
              {node.score != null && (
                <MetaRow label="Fused score" value={node.score.toFixed(3)} accent />
              )}
              {node.similarity != null && (
                <MetaRow label="Vector similarity" value={node.similarity.toFixed(3)} />
              )}
              {(node.meta?.scoreGraph ?? 0) > 0 && (
                <MetaRow label="Graph score" value={node.meta!.scoreGraph!.toFixed(3)} />
              )}
              {node.meta?.answerOverlap != null && (
                <MetaRow label="Answer overlap" value={node.meta.answerOverlap.toFixed(2)} />
              )}
              {node.meta?.connections != null && (
                <MetaRow label="Connections" value={String(node.meta.connections)} />
              )}
            </dl>
          </section>
        )}

        {/* exact context handed to the LLM — hyper-transparency is the point */}
        {node.meta?.snippet && (
          <section>
            <div className="flex items-center justify-between gap-2">
              <InspectorLabel>Context</InspectorLabel>
              <CopyContextButton text={node.meta.snippet} />
            </div>
            <pre
              className={cn(
                "mt-2 overflow-x-auto whitespace-pre-wrap rounded-xl border border-zinc-200",
                "bg-[#FAFAFB] p-3 font-mono text-[12px] leading-relaxed text-zinc-700"
              )}
            >
              {node.meta.snippet}
            </pre>
          </section>
        )}

        {/* provenance */}
        {(node.meta?.owner || node.meta?.status || node.meta?.timestamp || age) && (
          <section>
            <InspectorLabel>Provenance</InspectorLabel>
            <dl className="mt-2 space-y-1.5">
              {node.meta?.owner && <MetaRow label="Owner" value={node.meta.owner} />}
              {node.meta?.status && <MetaRow label="Status" value={node.meta.status} />}
              {node.meta?.timestamp && (
                <MetaRow label="When" value={node.meta.timestamp} />
              )}
              {age && <MetaRow label="Age" value={age} />}
              {node.meta?.recency != null && (
                <MetaRow label="Recency multiplier" value={`×${node.meta.recency.toFixed(2)}`} />
              )}
            </dl>
          </section>
        )}
      </div>

      {/* footer */}
      {sourceUrl && (
        <div className="border-t border-[#131316] p-3">
          <a
            href={sourceUrl}
            target="_blank"
            rel="noreferrer"
            className={cn(
              "flex items-center justify-center gap-1.5 rounded-lg border border-[#131316] bg-white shadow-[2px_3px_0_0_#131316]",
              "py-2 text-xs font-bold text-[#131316] transition-transform duration-150",
              "hover:-translate-y-0.5"
            )}
          >
            <ExternalLink aria-hidden="true" className="h-3.5 w-3.5" /> Open source
          </a>
        </div>
      )}
    </motion.aside>
  );
}

function InspectorLabel({ children }: { children: React.ReactNode }) {
  return (
    <h3 className="font-mono text-[12px] font-medium uppercase tracking-[0.2em] text-zinc-500">
      {children}
    </h3>
  );
}

function CopyContextButton({ text }: { text: string }) {
  const [status, setStatus] = useState<"copy" | "copied" | "copy failed">("copy");
  const timer = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (timer.current != null) window.clearTimeout(timer.current);
    };
  }, []);

  const handleCopy = useCallback(() => {
    const flash = (next: "copied" | "copy failed") => {
      setStatus(next);
      if (timer.current != null) window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => setStatus("copy"), 1600);
    };
    // clipboard can be absent on plain http or denied by permissions
    (navigator.clipboard?.writeText(text) ?? Promise.reject()).then(
      () => flash("copied"),
      () => flash("copy failed")
    );
  }, [text]);

  return (
    <>
      <button
        type="button"
        aria-label={status === "copy" ? "Copy context" : status}
        onClick={handleCopy}
        className={cn(
          "inline-flex min-h-6 items-center gap-1 rounded-md border border-zinc-200 bg-white px-2 py-0.5",
          "font-mono text-[12px] font-medium uppercase tracking-wide text-zinc-600",
          "transition-colors hover:border-[#131316] hover:text-[#131316]",
          "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#131316]"
        )}
      >
        {status === "copied" ? (
          <Check aria-hidden="true" className="h-3 w-3 text-emerald-700" />
        ) : (
          <Copy aria-hidden="true" className="h-3 w-3" />
        )}
        <span>{status}</span>
      </button>
      <span role="status" className="sr-only">
        {status === "copy" ? "" : status === "copied" ? "Context copied" : "Copy failed"}
      </span>
    </>
  );
}

function MetaRow({
  label,
  value,
  accent,
}: {
  label: string;
  value: string;
  accent?: boolean;
}) {
  return (
    <div className="flex items-center justify-between gap-3 text-xs">
      <dt className="shrink-0 text-zinc-500">{label}</dt>
      <dd
        className={cn(
          "min-w-0 break-words text-right font-mono text-[12px]",
          accent ? "font-bold text-emerald-700" : "text-zinc-700"
        )}
      >
        {value}
      </dd>
    </div>
  );
}

function IconButton({
  label,
  onClick,
  children,
}: {
  label: string;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      onClick={onClick}
      className={cn(
        "flex h-7 w-7 items-center justify-center rounded-lg text-zinc-500",
        "transition-colors hover:bg-zinc-100 hover:text-[#131316]"
      )}
    >
      {children}
    </button>
  );
}
