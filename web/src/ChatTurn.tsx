import { useLayoutEffect, useRef, type ReactNode } from "react";
import gsap from "gsap";

export function ChatTurn({ user, animate, children }: { user: boolean; animate: boolean; children: ReactNode }) {
  const row = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    if (!animate || !row.current) return;
    const media = gsap.matchMedia();
    media.add("(prefers-reduced-motion: no-preference)", () => {
      gsap.from(row.current, { y: 9, opacity: .35, duration: .28, ease: "power2.out", clearProps: "transform,opacity" });
    });
    return () => media.revert();
  }, []);
  return <article className={user ? "turn turn-user" : "turn turn-mechanic"} ref={row}>
    {!user && <div className="turn-byline"><span className="chat-mark" aria-hidden="true"><img className="mechanic-mark" src="/mechanic-mark.png" alt=""/></span>Цифровой механик</div>}
    {children}
  </article>;
}

export function ChatWait({ label }: { label: string }) {
  const dots = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    const media = gsap.matchMedia();
    media.add("(prefers-reduced-motion: no-preference)", () => {
      if (dots.current) gsap.to(dots.current.children, { y: -3, opacity: 1, duration: .42, stagger: .12, repeat: -1, yoyo: true, ease: "sine.inOut" });
    });
    return () => media.revert();
  }, []);
  return <div className="chat-wait" role="status"><span ref={dots} aria-hidden="true"><i/><i/><i/></span>{label}</div>;
}
