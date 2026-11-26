import { useEffect, useRef, useState } from "react";
import { dialogPath, type Evidence, evidenceLabel, type Profile, request } from "./api";

export function SourcePage({ profile, dialogId, source, back }: {
  profile: Profile;
  dialogId: string;
  source: Evidence;
  back: () => void;
}) {
  const [imageUrl, setImageUrl] = useState("");
  const [pdfUrl, setPdfUrl] = useState("");
  const [zoom, setZoom] = useState(100);
  const [pageError, setPageError] = useState("");
  const [pdfError, setPdfError] = useState("");
  const [loadingPdf, setLoadingPdf] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const pdfLink = useRef<HTMLAnchorElement>(null);
  const base = dialogPath(dialogId) + "/sources/" + encodeURIComponent(source.source_id);
  const box = source.bbox;
  const validBox = box?.length === 4 && box.every((position) => position >= 0 && position <= 1)
    && box[2] > box[0] && box[3] > box[1];

  useEffect(() => {
    heading.current?.focus();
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
  }, [base, profile]);

  useEffect(() => {
    if (!pdfUrl) return;
    pdfLink.current?.focus();
    return () => URL.revokeObjectURL(pdfUrl);
  }, [pdfUrl]);

  async function preparePdf() {
    setLoadingPdf(true);
    setPdfError("");
    try {
      const response = await request(profile, base + "/pdf");
      const body = await response.blob();
      setPdfUrl(URL.createObjectURL(body));
    } catch (error) {
      setPdfError((error as Error).message);
    } finally {
      setLoadingPdf(false);
    }
  }

  return <section className="manual-page" aria-labelledby="source-heading">
    <button type="button" className="secondary back-button" onClick={back}>← Вернуться к диалогу</button>
    <div className="page-heading">
      <h1 id="source-heading" tabIndex={-1} ref={heading}>{source.manual}</h1>
      <p>PDF, страница {source.pdf_page}{source.revision && <> · {source.revision}</>}</p>
    </div>
    <div className="source-layout">
      <aside className="panel source-context">
        <h2>{evidenceLabel(source)}</h2>
        {source.section && <p className="source-section">{source.section}</p>}
        <blockquote>{source.quote ?? source.text}</blockquote>
        <p className="muted">Применимость<br/>
          <strong>{Array.isArray(source.engine_scope) ? source.engine_scope.join(", ") : source.engine_scope}</strong>
        </p>
        {pdfUrl
          ? <a ref={pdfLink} className="secondary button-link" href={pdfUrl + "#page=" + source.pdf_page}
              target="_blank" rel="noreferrer">Открыть оригинал PDF ↗</a>
          : <button type="button" className="secondary" disabled={loadingPdf}
              onClick={() => void preparePdf()}>{loadingPdf ? "Загружаем PDF…" : "Загрузить оригинал PDF"}</button>}
        {pdfError && <p className="error" role="alert">{pdfError}</p>}
      </aside>
      <div className="panel source-viewer">
        <div className="section-header viewer-header">
          <h2>Страница {source.pdf_page}</h2>
          <div className="zoom-controls" aria-label="Масштаб страницы">
            <button className="secondary icon-button" type="button" aria-label="Уменьшить страницу"
              disabled={zoom <= 75 || !imageUrl} onClick={() => setZoom(zoom - 25)}>−</button>
            <output>{zoom}%</output>
            <button className="secondary icon-button" type="button" aria-label="Увеличить страницу"
              disabled={zoom >= 250 || !imageUrl} onClick={() => setZoom(zoom + 25)}>+</button>
          </div>
        </div>
        {pageError && <p className="error" role="alert">{pageError}</p>}
        {!pageError && !imageUrl && <p role="status">Загружаем страницу…</p>}
        {imageUrl && <div className="page-scroll" aria-label="Изображение страницы" tabIndex={0}>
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
