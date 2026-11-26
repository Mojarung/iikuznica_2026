import { useEffect, useRef, useState } from "react";
import { dialogPath, request, type Evidence, type Profile } from "./api";

// Vertical bounds in the original portrait PDF. Only show a detail for its reviewed passage.
const figures: Record<string, { section: string; label: string; top: number; bottom: number }> = {
  "yamz-536-rk/2013/336": { section: "Окончательная затяжка крепления распределительного вала",
    label: "Распределительный вал ЯМЗ-536 и болты крепления", top: .12, bottom: .56 },
  "zmz-5234-rk/2025, 5-е издание/24": { section: "Устройство и привод масляного насоса",
    label: "Масляный насос ЗМЗ-5234.10 в разрезе, рисунок 13", top: .215, bottom: .695 },
  "zmz-4090-re-rk/2025, 10-е издание/7": { section: "Указатель уровня масла. Вид двигателя справа",
    label: "Вид справа на двигатель ЗМЗ-40904.10, рисунок 3", top: .04, bottom: .78 },
  "zmz-4090-re-rk/2025, 10-е издание/14": { section: "Указатель уровня масла. Вид двигателя справа",
    label: "Вид справа на двигатель ЗМЗ-40905.10, рисунок 10", top: .04, bottom: .76 },
};

export function SourcePreview({ profile, dialogId, source }: {
  profile: Profile; dialogId: string; source: Evidence;
}) {
  const frame = useRef<HTMLSpanElement>(null);
  const [url, setUrl] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    let objectUrl = "";
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return;
      observer.disconnect();
      const path = dialogPath(dialogId) + "/sources/" + encodeURIComponent(source.source_id) + "/page";
      request(profile, path, { signal: controller.signal }).then((r) => r.blob()).then((blob) => {
        if (!controller.signal.aborted) {
          objectUrl = URL.createObjectURL(blob);
          setUrl(objectUrl);
        }
      }).catch(() => { /* The source link remains available if the preview cannot load. */ });
    });
    if (frame.current) observer.observe(frame.current);
    return () => { observer.disconnect(); controller.abort(); if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [dialogId, profile, source.source_id]);
  const candidate = figures[[source.manual_id, source.revision, source.pdf_page].join("/")];
  const detail = source.verified && candidate?.section === source.section ? candidate : undefined;
  return <span ref={frame} className={detail ? "source-preview manual-figure" : "source-preview"}
    style={detail ? { aspectRatio: String(1 / (Math.SQRT2 * (detail.bottom - detail.top))) } : undefined}>
    {url && <img src={url} alt={detail?.label ?? ""} decoding="async"
      style={detail ? { transform: `translateY(-${100 * detail.top}%)` } : undefined}/>}
  </span>;
}
