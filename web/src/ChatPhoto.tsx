import { useEffect, useRef, useState } from "react";
import { checkDate, photoPath, request, type Profile } from "./api";

export function ChatPhoto({ profile, dialogId, id, number, addedAt, checkedAt, reference, enabled }: {
  profile: Profile; dialogId: string; id: string; number?: number; addedAt: string; checkedAt?: string;
  reference?: boolean; enabled: boolean;
}) {
  const container = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const preview = useRef<HTMLDialogElement>(null);
  const [url, setUrl] = useState("");
  const [failed, setFailed] = useState(false);
  useEffect(() => {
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
  }, [profile, dialogId, id, enabled]);
  return <div className="chat-photo" ref={container}>
    {enabled && url ? <>
      <button type="button" ref={opener} className="chat-photo-open" aria-label="Увеличить снимок"
        onClick={() => preview.current?.showModal()}><img src={url} alt="Снимок для осмотра" /></button>
      <dialog ref={preview} className="chat-photo-modal" aria-label="Снимок для осмотра"
        onClose={() => opener.current?.focus()}>
        <img src={url} alt="Снимок для осмотра"/>
        <button type="button" onClick={() => preview.current?.close()}>Закрыть</button>
      </dialog>
    </> : <small>{!enabled ? "Фотоосмотр выключен" : failed ? "Снимок недоступен" : "Загружаю снимок"}</small>}
    <small>{number !== undefined && `Кадр №${number} · `}{reference ? "Для сравнения" : "Фото добавлено"} {checkDate(addedAt)}</small>
    {!reference && checkedAt && <small>Аудиопроверка {checkDate(checkedAt)}</small>}
  </div>;
}
