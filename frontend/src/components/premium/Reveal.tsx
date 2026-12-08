import { useEffect, useRef, useState, type CSSProperties, type ElementType, type ReactNode } from "react";
import { useReducedMotion } from "./prefs";

/** Fades/lifts its children in once when they scroll into view. Content is always visible without JS motion. */
export default function Reveal({ children, delay = 0, as: Tag = "div", className = "" }: { children: ReactNode; delay?: number; as?: ElementType; className?: string }) {
  const ref = useRef<HTMLElement>(null);
  const reduced = useReducedMotion();
  const [on, setOn] = useState(false);
  useEffect(() => {
    const el = ref.current; if (!el) return;
    if (reduced || typeof IntersectionObserver === "undefined") { setOn(true); return; }
    const io = new IntersectionObserver(([e]) => { if (e.isIntersecting) { setOn(true); io.disconnect(); } }, { threshold: 0.12, rootMargin: "0px 0px -6% 0px" });
    io.observe(el); return () => io.disconnect();
  }, [reduced]);
  return <Tag ref={ref} className={`reveal ${on ? "in" : ""} ${className}`} style={{ "--d": `${delay}ms` } as CSSProperties}>{children}</Tag>;
}
