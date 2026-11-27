import { useEffect, useRef, useState } from "react";
import { Icon } from "./Icon";
import { VehiclePlate } from "./VehiclePlate";
import { api, checkDate, type Profile } from "./api";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { useMediaQuery } from "@/lib/useMediaQuery";

type Entry = { dialog_id: string; vehicle_id: string; session_id: string; title: string; updated_at: string };

export function ChatHistory({ profile, currentId, version, disabled, open, start }: {
  profile: Profile; currentId?: string; version?: number; disabled: boolean; start: () => void; open: (id: string) => void;
}) {
  const desktop = useMediaQuery("(min-width: 1200px)");
  const [panelOpen, setPanelOpen] = useState(false);
  const [items, setItems] = useState<Entry[]>([]);
  const [more, setMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);
  const retryOffset = useRef(0);
  const visible = desktop || panelOpen;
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

  const list = <div className="chat-history-list" aria-busy={loading}>
    {!loading && !error && !items.length && <p className="muted">Сохранённых чатов пока нет.</p>}
    {items.map(item => <Button variant="ghost" className="history-entry" title={item.title} disabled={disabled}
      key={item.dialog_id} aria-current={currentId === item.dialog_id || undefined}
      onClick={() => { setPanelOpen(false); if (currentId !== item.dialog_id) open(item.dialog_id); }}>
      <strong>{item.title}</strong><VehiclePlate value={item.vehicle_id}/><small>Запись {item.session_id}</small>
      <small>Обновлён {checkDate(item.updated_at)}</small>
    </Button>)}
    {loading && !items.length && <div role="status" aria-label="Загружаем историю"><Skeleton className="h-12" /></div>}
    {error && <p className="error" role="alert">{error}</p>}
    {!loading && (more || error) && <Button variant="outline" onClick={() => void load(error ? retryOffset.current : items.length)}>
      {error ? "Повторить" : "Ещё чаты"}
    </Button>}
  </div>;

  const newChat = <Button variant="outline" disabled={disabled} onClick={() => { setPanelOpen(false); start(); }}>
    <Icon name="compose"/>Новый чат
  </Button>;

  if (desktop) return <aside className="chat-history" aria-label="История чатов">
    <div className="history-header"><h2>История чатов</h2>{newChat}</div>
    {list}
  </aside>;

  return <div className="mobile-chats">
    <Sheet open={panelOpen} onOpenChange={setPanelOpen}>
      <SheetTrigger render={<Button variant="outline" aria-label="История чатов" />}>
        История чатов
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
