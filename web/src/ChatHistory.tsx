import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import { Icon } from "./Icon";
import { russianPlateParts } from "./vehicleSearch";
import { api, checkDate, type Profile } from "./api";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { useMediaQuery } from "@/lib/useMediaQuery";

type Entry = { dialog_id: string; vehicle_id: string; session_id: string; title: string; updated_at: string };

const historyDate = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric", month: "short", timeZone: "Europe/Moscow",
});
const historyPreference = "mechanic-history-collapsed";

export function ChatHistory({ profile, currentId, version, disabled, vehiclePicker, open, start }: {
  profile: Profile; currentId?: string; version?: number; disabled: boolean; start: () => void; open: (id: string) => void;
  vehiclePicker: ReactNode;
}) {
  const desktop = useMediaQuery("(min-width: 960px)");
  const [panelOpen, setPanelOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(() => {
    try {
      return localStorage.getItem(historyPreference) === "true";
    } catch {
      return false;
    }
  });
  const listId = useId();
  const [items, setItems] = useState<Entry[]>([]);
  const [more, setMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);
  const retryOffset = useRef(0);
  const visible = desktop ? !collapsed : panelOpen;
  useEffect(() => {
    if (visible) void load(0);
    return () => request.current?.abort();
  }, [profile, currentId, version, visible]);

  async function load(offset: number) {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    retryOffset.current = offset;
    setLoading(true);
    setError("");
    try {
      const page = await api<{ items: Entry[]; has_more: boolean }>(profile, "/dialogs?offset=" + offset, { signal: controller.signal });
      if (controller.signal.aborted) return;
      setItems(previous => offset ? [...new Map([...previous, ...page.items].map(row => [row.dialog_id, row])).values()] : page.items);
      setMore(page.has_more);
    } catch (failure) {
      if (!controller.signal.aborted) setError((failure as Error).message);
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }

  function toggleDesktopHistory() {
    const next = !collapsed;
    setCollapsed(next);
    try {
      localStorage.setItem(historyPreference, String(next));
    } catch {
      // The current view remains usable without browser storage.
    }
  }

  const list = <div id={listId} className="chat-history-list" hidden={desktop && collapsed} aria-busy={loading}>
    {!loading && !error && !items.length && <p className="muted">Сохранённых чатов пока нет.</p>}
    {items.map(item => {
      const plate = russianPlateParts(item.vehicle_id);
      return <Button variant="ghost" className="history-entry" title={`${item.title}\n${item.vehicle_id} · Запись ${item.session_id} · ${checkDate(item.updated_at)}`}
        disabled={disabled} key={item.dialog_id} aria-current={currentId === item.dialog_id || undefined}
        onClick={() => { setPanelOpen(false); if (currentId !== item.dialog_id) open(item.dialog_id); }}>
        <span className="history-entry-meta">
          <span className="history-entry-plate">{plate ? <>
            {`${plate.head}${plate.digits}${plate.suffix}`}{" "}<span className="history-entry-region">{plate.region}</span>
          </> : item.vehicle_id}</span>
          <time dateTime={item.updated_at}>{historyDate.format(new Date(item.updated_at))}</time>
          <span className="sr-only">Запись {item.session_id}</span>
        </span>
        <strong>{item.title}</strong>
      </Button>;
    })}
    {loading && !items.length && <div role="status" aria-label="Загружаем историю"><Skeleton className="h-12" /></div>}
    {error && <p className="error" role="alert">{error}</p>}
    {!loading && (more || error) && <Button variant="outline" onClick={() => void load(error ? retryOffset.current : items.length)}>
      {error ? "Повторить" : "Ещё чаты"}
    </Button>}
  </div>;

  const newChat = <Button variant="outline" className="history-new-chat" disabled={disabled}
    aria-label="Новый чат" title="Новый чат" onClick={() => { setPanelOpen(false); start(); }}>
    <Icon name="compose"/><span>Новый чат</span>
  </Button>;

  if (desktop) {
    const toggleLabel = collapsed ? "Показать историю чатов" : "Скрыть историю чатов";
    return <aside className="chat-history" data-collapsed={collapsed || undefined} aria-label="История чатов">
      <div className="history-header">
        {vehiclePicker}
        <div className="history-toolbar">
          <h2 hidden={collapsed}>История чатов</h2>
          <div className="history-toolbar-actions">
            <Button type="button" variant="ghost" size="icon" className="history-toggle"
              aria-expanded={!collapsed} aria-controls={listId} aria-label={toggleLabel} title={toggleLabel} onClick={toggleDesktopHistory}>
              <Icon name={collapsed ? "historyOpen" : "historyClose"}/>
              {collapsed && <span>История</span>}
            </Button>
            {newChat}
          </div>
        </div>
      </div>
      {list}
    </aside>;
  }

  return <div className="mobile-chats">
    {vehiclePicker}
    <Sheet open={panelOpen} onOpenChange={setPanelOpen}>
      <SheetTrigger render={<Button variant="outline" className="mobile-history-trigger" aria-label="История чатов" />}>
        <Icon name="history"/><span>История</span>
      </SheetTrigger>
      <SheetContent side="left" className="history-sheet">
        <SheetTitle>История чатов</SheetTitle>
        <SheetDescription className="sr-only">Откройте сохранённый диалог или начните новый.</SheetDescription>
        {newChat}
        {list}
      </SheetContent>
    </Sheet>
    {newChat}
  </div>;
}
