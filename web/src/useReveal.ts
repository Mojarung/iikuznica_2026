import { useLayoutEffect, useRef } from "react";
import gsap from "gsap";

export function useReveal<T extends HTMLElement>(state: string | undefined) {
  const ref = useRef<T>(null);
  useLayoutEffect(() => {
    const element = ref.current;
    if (!element) return;
    const motion = gsap.matchMedia();
    motion.add("(prefers-reduced-motion: no-preference)", () => {
      gsap.from(element, {y: 8, opacity: .45, duration: .26, ease: "power2.out", clearProps: "transform,opacity"});
    });
    return () => motion.revert();
  }, [state]);
  return ref;
}
