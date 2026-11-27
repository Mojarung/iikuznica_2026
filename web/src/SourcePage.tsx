import { ArrowLeft, Download, Minus, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { useEffect, useRef, useState } from "react";
import { dialogPath, type Evidence, evidenceLabel, type Profile, request } from "./api";

export function SourcePage({ profile, dialogId, source, back }: {
  profile: Profile;
  dialogId: string;
  source: Evidence;
  back: () => void;
}) {
  const [imageUrl, setImageUrl] = useState("");
  const [zoom, setZoom] = useState(100);
  const [pageError, setPageError] = useState("");
  const [pdfError, setPdfError] = useState("");
  const [loadingPdf, setLoadingPdf] = useState(false);
  const [pageAttempt, setPageAttempt] = useState(0);
  const pdfRequest = useRef<AbortController | null>(null);
  useEffect(() => () => pdfRequest.current?.abort(), []);
  const heading = useRef<HTMLHeadingElement>(null);
  const base = dialogPath(dialogId) + "/sources/" + encodeURIComponent(source.source_id);
  const box = source.bbox;
  const validBox = box?.length === 4 && box.every((position) => position >= 0 && position <= 1)
    && box[2] > box[0] && box[3] > box[1];

  useEffect(() => { heading.current?.focus(); }, []);

  useEffect(() => {
    setPageError("");
    setImageUrl("");
    const controller = new AbortController();
    let url: string | undefined;
    request(profile, base + "/page", { signal: controller.signal })
      .then((response) => response.blob())
      .then((page) => {
        if (controller.signal.aborted) return;
        url = URL.createObjectURL(page);
        setImageUrl(url);
      })
      .catch((error) => { if (!controller.signal.aborted) setPageError(error.message); });
    return () => {
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [base, profile, pageAttempt]);

  async function downloadPdf() {
    if (pdfRequest.current) return;
    const controller = new AbortController();
    pdfRequest.current = controller;
    const { signal } = controller;
    setLoadingPdf(true);
    setPdfError("");
    try {
      const response = await request(profile, base + "/pdf", { signal });
      const body = await response.blob();
      if (signal.aborted) return;
      const url = URL.createObjectURL(body);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${source.manual.replace(/[<>:"/\\|?*]/g, "-")}.pdf`;
      document.body.append(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
    } catch (error) {
      if (!signal.aborted) setPdfError((error as Error).message);
    } finally {
      pdfRequest.current = null;
      if (!signal.aborted) setLoadingPdf(false);
    }
  }

  return <section className="manual-page" aria-labelledby="source-heading">
    <Button variant="ghost" className="back-button" onClick={back}><ArrowLeft/>Вернуться к диалогу</Button>
    <div className="page-heading">
      <h1 id="source-heading" tabIndex={-1} ref={heading}>{source.manual}</h1>
      <p>Страница {source.pdf_page} в PDF{source.revision && <> · {source.revision}</>}</p>
    </div>
    <div className="source-layout">
      <aside className="panel source-context">
        <h2><Badge variant="secondary">{evidenceLabel(source)}</Badge></h2>
        {!source.verified && <p className="muted">Сверьте этот фрагмент с руководством перед работой.</p>}
        {source.section && <p className="source-section">{source.section}</p>}
        <blockquote>{source.quote ?? source.text}</blockquote>
        <p className="muted">Для двигателя<br/>
          <strong>{Array.isArray(source.engine_scope) ? source.engine_scope.join(", ") : source.engine_scope}</strong>
        </p>
        <Button variant="outline" disabled={loadingPdf} onClick={() => void downloadPdf()}>
          <Download aria-hidden="true"/>{loadingPdf ? "Готовим файл…" : pdfError ? "Повторить скачивание" : "Скачать руководство (PDF)"}
        </Button>
        {pdfError && <p className="error" role="alert">{pdfError}</p>}
      </aside>
      <div className="panel source-viewer">
        <div className="section-header viewer-header">
          <h2>Страница {source.pdf_page}</h2>
          <div className="zoom-controls" aria-label="Масштаб страницы">
            <Button variant="outline" size="icon-lg" aria-label="Уменьшить страницу"
              disabled={zoom <= 75 || !imageUrl} onClick={() => setZoom(zoom - 25)}><Minus/></Button>
            <output>{zoom}%</output>
            <Button variant="outline" size="icon-lg" aria-label="Увеличить страницу"
              disabled={zoom >= 250 || !imageUrl} onClick={() => setZoom(zoom + 25)}><Plus/></Button>
          </div>
        </div>
        {imageUrl && !pageError && <p className="page-viewer-help muted">{validBox && "Область цитаты выделена жёлтым. "}
          Нажмите «+», чтобы увеличить страницу. Увеличенную страницу можно прокручивать в стороны.</p>}
        {pageError && <div className="grid justify-items-start gap-2">
          <p className="error" role="alert">{pageError}</p>
          <Button variant="outline" onClick={() => setPageAttempt(attempt => attempt + 1)}>Повторить загрузку страницы</Button>
        </div>}
        {!pageError && !imageUrl && <div role="status"><p>Загружаем страницу…</p><Skeleton className="h-72 w-full" /></div>}
        {imageUrl && !pageError && <div className="page-scroll" aria-label="Изображение страницы" tabIndex={0}>
          <div className="page-image" style={{ width: zoom + "%" }}>
            <img src={imageUrl} decoding="async" alt={`${source.manual}, страница ${source.pdf_page}`}
              onError={() => setPageError("Не удалось показать страницу. Откройте оригинал PDF.")}/>
            {validBox && <span aria-hidden="true" className="page-highlight" style={{
              left: box[0] * 100 + "%", top: box[1] * 100 + "%",
              width: (box[2] - box[0]) * 100 + "%", height: (box[3] - box[1]) * 100 + "%",
            }}/>}
          </div>
        </div>}
      </div>
    </div>
  </section>;
}
