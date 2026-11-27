import type { ReactNode } from "react";

export function ChatTurn({ user, animate, children }: { user: boolean; animate: boolean; children: ReactNode }) {
  return <article className={user ? "turn turn-user" : "turn turn-mechanic"} data-arrive={animate || undefined}>
    {!user && <div className="turn-byline">Цифровой механик</div>}
    {children}
  </article>;
}

export function ChatWait({ label }: { label: string }) {
  return <div className="chat-wait" role="status"><span aria-hidden="true"><i/><i/><i/></span>{label}</div>;
}
