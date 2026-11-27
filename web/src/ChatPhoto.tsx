import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { useEffect, useRef, useState } from "react";
import { checkDate, photoPath, request, type Profile } from "./api";

export function ChatPhoto({ profile, dialogId, id, number, addedAt, checkedAt, reference, enabled }: {
  profile: Profile; dialogId: string; id: string; number?: number; addedAt: string; checkedAt?: string;
  reference?: boolean; enabled: boolean;
}) {
  const container = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const [attempt, setAttempt] = useState(0);
  const [url, setUrl] = useState("");
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    setUrl("");
    setFailed(false);
    if (!enabled || !container.current) return;
    const controller = new AbortController();
    let objectUrl = "";
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return;
      observer.disconnect();
      request(profile, photoPath(dialogId, id), { signal: controller.signal })
        .then(response => response.blob())
        .then(blob => {
          if (controller.signal.aborted) return;
          objectUrl = URL.createObjectURL(blob);
          setUrl(objectUrl);
        })
        .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    });
    observer.observe(container.current);
    return () => {
      observer.disconnect();
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [profile, dialogId, id, enabled, attempt]);
  return <div className="chat-photo" ref={container}>
    {enabled && url ? <Dialog>
      <DialogTrigger className="chat-photo-open" ref={opener} aria-label="Увеличить снимок">
        <img src={url} alt="Снимок для осмотра" onError={() => { setUrl(""); setFailed(true); }}/>
      </DialogTrigger>
      <DialogContent className="photo-dialog sm:max-w-2xl" finalFocus={opener}>
        <DialogTitle>{reference ? "Фото для сравнения" : "Снимок для осмотра"}</DialogTitle>
        <DialogDescription>{number !== undefined && "Кадр №" + number + " · "}{checkDate(addedAt)}</DialogDescription>
        <img src={url} alt="Снимок для осмотра"/>
      </DialogContent>
    </Dialog> : failed && enabled ? <div>
      <small>Снимок недоступен.</small>{" "}
      <Button variant="link" onClick={() => setAttempt(value => value + 1)}>Повторить загрузку</Button>
    </div> : <small>{!enabled ? "Фотоосмотр выключен" : "Загружаю снимок"}</small>}
    <small>{number !== undefined && `Кадр №${number} · `}{reference ? "Для сравнения" : "Фото добавлено"} {checkDate(addedAt)}</small>
    {!reference && checkedAt && <small>Аудиопроверка {checkDate(checkedAt)}</small>}
  </div>;
}
