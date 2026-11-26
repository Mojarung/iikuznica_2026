import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Icon } from "./Icon";
import { api, checkDate, type Profile } from "./api";

type Entry = {dialog_id: string; vehicle_id: string; session_id: string; title: string; updated_at: string};

const narrow = window.matchMedia("(max-width:720px)");
function subscribe(listener: () => void) {
  narrow.addEventListener("change", listener);
  return () => narrow.removeEventListener("change", listener);
}

export function ChatHistory({profile, currentId, version, disabled, open, start}: {
  profile: Profile; currentId?: string; version?: number; disabled: boolean; start: () => void; open: (id: string) => void;
}) {
  const mobile = useSyncExternalStore(subscribe, () => narrow.matches);
  const [collapsed, setCollapsed] = useState(false);
  const [items, setItems] = useState<Entry[]>([]);
  const [more, setMore] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const panel = useRef<HTMLDivElement>(null);
  const request = useRef<AbortController | null>(null);
  useEffect(() => {
    if (!mobile || panel.current?.matches(":popover-open")) void load(0);
    return () => request.current?.abort();
  }, [profile, currentId, version, mobile]);
  async function load(offset: number) {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    setError("");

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
    {!mobile && collapsed && <div className="history-rail"><button type="button" aria-label="Развернуть историю чатов" title="Развернуть историю чатов" onClick={() => setCollapsed(false)}><Icon name="sidebar"/></button><button type="button" aria-label="Новый чат" title="Новый чат" disabled={disabled} onClick={start}><Icon name="compose"/></button></div>}
    {mobile && <div className="mobile-chats">
      <button type="button" popoverTarget="chat-history" aria-label="История чатов"><Icon name="sidebar"/>Чаты</button>
      <button type="button" disabled={disabled} onClick={start} aria-label="Новый чат"><Icon name="compose"/></button>
    </div>}
    <div hidden={!mobile && collapsed} ref={panel} id="chat-history" popover={mobile ? "auto" : undefined} className="chat-history"
      onToggle={e => { if (mobile && e.newState === "open") void load(0); }}>
      <header><button className="start-chat" type="button" disabled={disabled} onClick={() => {
        if (mobile) panel.current?.hidePopover();
        start();
      }}><Icon name="compose"/>Новый чат</button>
      {!mobile && <button type="button" title="Свернуть историю чатов" aria-label="Свернуть историю чатов" onClick={() => setCollapsed(true)}><Icon name="sidebar"/></button>}
      {mobile && <button type="button" aria-label="Закрыть историю" popoverTarget="chat-history" popoverTargetAction="hide">×</button>}</header>
      <h2>История чатов</h2>
      {!loading && !error && !items.length && <p>Сохранённых чатов пока нет.</p>}
      {items.map(item => <button type="button" className="history-entry" title={item.title} disabled={disabled} key={item.dialog_id} aria-current={currentId === item.dialog_id ? "true" : undefined}
        onClick={() => {if (mobile) panel.current?.hidePopover(); if (currentId !== item.dialog_id) open(item.dialog_id);}}>
        <strong>{item.title}</strong><small>{item.vehicle_id} · {item.session_id} · {checkDate(item.updated_at)}</small>
      </button>)}
      {loading && !items.length && <p role="status">Загрузка…</p>}
      {error && <p role="alert">{error}</p>}
      {!loading && (more || error) && <button onClick={() => void load(items.length)}>{error ? "Повторить" : "Ещё чаты"}</button>}
    </div>
  </>;
}
