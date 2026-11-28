import { useEffect, useState } from "react";
import { Icon } from "./Icon";
import { Button } from "@/components/ui/button";

function playbackUrl(value?: string) {
  if (!value) return;
  try {
    const url = new URL(value, window.location.origin);
    if (!url.username && !url.password &&
      (url.protocol === "https:" || (url.protocol === "http:" && url.origin === window.location.origin))) return url;
  } catch {
    // A malformed recording URL is shown as unavailable.
  }
}

function waveformOf(track: AudioBuffer) {
  const peaks = Array<number>(40).fill(0);
  const stride = Math.max(1, Math.floor(track.length / 32_000));
  for (let channel = 0; channel < track.numberOfChannels; channel++) {
    const samples = track.getChannelData(channel);
    for (let index = 0; index < samples.length; index += stride) {
      const bar = Math.floor(index * peaks.length / samples.length);
      peaks[bar] = Math.max(peaks[bar], Math.abs(samples[index]));
    }
  }
  const loudest = Math.max(...peaks, 0.01);
  return peaks.map(peak => peak / loudest);
}

export function ChatRecording({ sessionId, audioUrl }: { sessionId: string; audioUrl: string }) {
  const [failed, setFailed] = useState(false);
  const [opened, setOpened] = useState(false);
  const [media, setMedia] = useState<string>();
  const [waveform, setWaveform] = useState<number[]>([]);
  const url = playbackUrl(audioUrl);

  useEffect(() => {
    if (!opened || !audioUrl) return;
    const source = playbackUrl(audioUrl);
    if (!source) return;
    if (source.origin !== window.location.origin || typeof OfflineAudioContext !== "function") {
      setMedia(source.href);
      return;
    }
    const controller = new AbortController();
    let objectUrl: string | undefined;
    void (async () => {
      try {
        const response = await fetch(source.href, { signal: controller.signal });
        if (!response.ok) throw new Error("Audio unavailable");
        const file = await response.blob();
        if (controller.signal.aborted) return;
        objectUrl = URL.createObjectURL(file);
        setMedia(objectUrl);
        const decoder = new OfflineAudioContext(1, 1, 44100);
        const track = await decoder.decodeAudioData(await file.arrayBuffer());
        if (!controller.signal.aborted) setWaveform(waveformOf(track));
      } catch {
        // A codec that cannot be decoded for the preview may still play natively.
        if (!controller.signal.aborted && !objectUrl) setMedia(source.href);
      }
    })();
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [audioUrl, opened]);

  if (!url) return null;
  return <section className="result-recording" aria-label="Аудиозапись двигателя">
    {failed ? <p className="recording-availability" role="status">Не удалось загрузить аудио</p>
      : media ? <>
        {waveform.length > 0 && <div className="recording-waveform" aria-hidden="true">
          {waveform.map((peak, index) => <span key={index} style={{ height: `${4 + 92 * peak}%` }}/>)}
        </div>}
        <audio controls preload="metadata" src={media} aria-label={`Слушать запись ${sessionId}`} onError={() => setFailed(true)}/>
      </> : <Button type="button" variant="outline" className="recording-open" disabled={opened}
        onClick={() => setOpened(true)}><Icon name="audio"/>{opened ? "Загружаем аудио…" : "Открыть аудио"}</Button>}
  </section>;
}
