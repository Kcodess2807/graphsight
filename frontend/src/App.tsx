import { Component, useEffect, useRef, type ReactNode } from "react";
import { BrowserRouter, Routes, Route, useLocation } from "react-router-dom";
import { MotionConfig } from "framer-motion";
import { PageMessage } from "@/components/PageMessage";
import { LandingPage } from "@/components/landing/LandingPage";
import { DemoPage } from "@/components/demo/DemoPage";
import { MemoryImport } from "@/components/memory/MemoryImport";
import { MemoryPreview } from "@/components/memory/MemoryPreview";
import { MemoryStudio } from "@/components/memory/MemoryStudio";
import GraphsightConceptsDoc from "@/components/docs/GraphsightConceptsDoc";

// one broken trace shouldn't blank the whole app
class CrashBoundary extends Component<{ children: ReactNode }, { crashed: boolean }> {
  state = { crashed: false };
  static getDerivedStateFromError() {
    return { crashed: true };
  }
  render() {
    return this.state.crashed ? (
      <PageMessage
        title="This view crashed"
        body="Something in the page or the trace couldn't be rendered. Reload, or open a different trace."
      />
    ) : (
      this.props.children
    );
  }
}

// the live Studio needs the backend; deployed static builds hide it so
// visitors never hit a broken page. dev builds (or the flag) show it.
const SHOW_STUDIO =
  import.meta.env.DEV || import.meta.env.VITE_ENABLE_STUDIO === "1";

// a client-side route change resets nothing on its own
function RouteFocus() {
  const { pathname } = useLocation();
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    window.scrollTo(0, 0);
    document.querySelector<HTMLElement>("main")?.focus({ preventScroll: true });
  }, [pathname]);
  return null;
}

function AppRoutes() {
  return (
    <Routes>
      {/* root: the landing page — pip packages + hosted engine pitch */}
      <Route path="/" element={<LandingPage />} />
      {/* mock data with simulated tracing, no backend needed */}
      <Route path="/memory/preview" element={<MemoryPreview />} />
      {/* render an external trace (graphsight-langgraph) — drop/paste JSON */}
      <Route path="/memory/import" element={<MemoryImport />} />
      <Route path="/docs/concepts" element={<GraphsightConceptsDoc />} />
      {/* ingest a repo, ask it, teach it a fact: needs the backend */}
      <Route path="/demo" element={<DemoPage />} />
      {SHOW_STUDIO && (
        <>
          {/* the live studio: backend-wired, sample fallback */}
          <Route path="/studio" element={<MemoryStudio />} />
          <Route path="/memory" element={<MemoryStudio />} />
        </>
      )}
      <Route
        path="*"
        element={
          <PageMessage
            title="Page not found"
            body="That link doesn't match a page here. The sample trace runs without a backend."
          />
        }
      />
    </Routes>
  );
}

export default function App() {
  return (
    <MotionConfig reducedMotion="user">
      <BrowserRouter>
        <RouteFocus />
        <CrashBoundary>
          <AppRoutes />
        </CrashBoundary>
      </BrowserRouter>
    </MotionConfig>
  );
}
