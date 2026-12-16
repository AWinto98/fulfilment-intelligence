import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { chime } from "./signal";
import "./power.css";

type Phase = "minimal" | "shutdown" | "terminal" | "return" | "restoring";
const quiet = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
export function usePower() {
  const [phase, setPhase] = useState<Phase>("minimal");
  const top = useRef(0);
  const focused = useRef<HTMLElement | null>(null);
  const terminal = phase === "terminal" || phase === "return";
  const enter = useCallback(() => {
    top.current = window.scrollY;
    focused.current = document.activeElement as HTMLElement | null;
    chime("in");
    setPhase(quiet() ? "terminal" : "shutdown");
  }, []);
  const exit = useCallback(() => {
    chime("out");
    setPhase(
      quiet() || document.querySelector(".terminal.still")
        ? "minimal"
        : "return",
    );
  }, []);
  const reset = useCallback(() => {
    setPhase("minimal");
    focused.current = null;
  }, []);
  useLayoutEffect(() => {
    if (terminal) window.scrollTo(0, 0);
    else if (phase !== "shutdown" && focused.current) {
      window.scrollTo(0, top.current);
      focused.current.focus({ preventScroll: true });
      focused.current = null;
    }
  }, [terminal, phase]);
  useEffect(() => {
    if (phase === "minimal" || phase === "terminal") return;
    const next = {
      shutdown: "terminal",
      return: "restoring",
      restoring: "minimal",
    } as const;
    const timer = setTimeout(
      () => setPhase(next[phase]),
      phase === "restoring" ? 275 : 330,
    );
    function escape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.stopImmediatePropagation();
        setPhase("minimal");
      }
    }
    document.addEventListener("keydown", escape, true);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("keydown", escape, true);
    };
  }, [phase]);
  const switching = phase === "shutdown" || phase === "return";
  const shutter =
    switching || phase === "restoring" ? (
      <div key={phase} className={"shutter " + phase} aria-hidden="true" />
    ) : null;
  return {
    terminal,
    enter,
    exit,
    reset,
    switching,
    shutter,
    ready: phase === "minimal" || phase === "restoring",
  };
}
