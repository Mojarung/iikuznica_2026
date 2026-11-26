import { useEffect, useRef, useState } from "react";
import { api, checkDate, type Profile } from "./api";

type Entry = {dialog_id: string; vehicle_id: string; session_id: string; title: string; updated_at: string};

export function ChatHistory({profile, currentId, disabled, open}: {
  profile: Profile; currentId?: string; disabled: boolean; open: (id: string) => void;
}) {
  const [items, setItems] = useState<Entry[]>([]);
  const [more, setMore] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const panel = useRef<HTMLDivElement>(null);
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);
  async function load(offset: number) {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    setError("");
    if (!offset) { setItems([]); setMore(false); }
    try {
      const page = await api<{items: Entry[]; has_more: boolean}>(profile, "/dialogs?offset=" + offset, {signal: controller.signal});
      if (controller.signal.aborted) return;
      setItems(previous => offset ? [...new Map([...previous,...page.items].map(row => [row.dialog_id,row])).values()] : page.items);
      setMore(page.has_more);
    } catch (failure) {
      if (!controller.signal.aborted) setError((failure as Error).message);
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }
  return <>
    <button type="button" popoverTarget="chat-history" disabled={disabled}>История чатов</button>
    <div ref={panel} id="chat-history" popover="auto" className="chat-history"
      onToggle={e => { if (e.newState === "open") void load(0); else request.current?.abort(); }}>
      <header><h2>История чатов</h2><button type="button" aria-label="Закрыть историю" popoverTarget="chat-history" popoverTargetAction="hide">×</button></header>
      {!loading && !error && !items.length && <p>Сохранённых чатов пока нет.</p>}
      {items.map(item => <button type="button" key={item.dialog_id} aria-current={currentId === item.dialog_id ? "true" : undefined}
        onClick={() => {panel.current?.hidePopover(); if (currentId !== item.dialog_id) open(item.dialog_id);}}>
        <strong>{item.title}</strong><small>{item.vehicle_id} · {item.session_id} · {checkDate(item.updated_at)}</small>
      </button>)}
      {loading && <p role="status">Загрузка…</p>}
      {error && <p role="alert">{error}</p>}
      {!loading && (more || error) && <button onClick={() => void load(items.length)}>{error ? "Повторить" : "Ещё чаты"}</button>}
    </div>
  </>;
}
