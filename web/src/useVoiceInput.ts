import { useCallback, useLayoutEffect, useRef, useState } from "react";

type RecognitionResult = ArrayLike<{ transcript: string }> & { isFinal: boolean };

interface BrowserRecognition {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onstart: (() => void) | null;
  onend: (() => void) | null;
  onresult: ((event: { resultIndex: number; results: ArrayLike<RecognitionResult> }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}

type RecognitionConstructor = new () => BrowserRecognition;
type SpeechWindow = Window & {
  SpeechRecognition?: RecognitionConstructor;
  webkitSpeechRecognition?: RecognitionConstructor;
};
type Phase = "idle" | "starting" | "listening" | "stopping";

const errors: Record<string, string> = {
  "not-allowed": "Разрешите доступ к микрофону в настройках сайта.",
  "service-not-allowed": "Браузер заблокировал распознавание речи.",
  "audio-capture": "Микрофон недоступен. Проверьте, что он подключён.",
  "no-speech": "Не удалось разобрать речь. Попробуйте ещё раз.",
  "network": "Сервис распознавания речи недоступен. Попробуйте ещё раз.",
  "language-not-supported": "Браузер не поддерживает распознавание русской речи.",
};
const genericError = "Не удалось запустить диктовку. Попробуйте ещё раз.";

export function useVoiceInput(scope: string, enabled: boolean, onTranscript: (text: string) => void) {
  const browser = window as SpeechWindow;
  const Recognition = browser.isSecureContext && (browser.SpeechRecognition ?? browser.webkitSpeechRecognition);
  const active = useRef<BrowserRecognition | undefined>(undefined);
  const [phase, setPhase] = useState<Phase>("idle");
  const [error, setError] = useState("");

  const release = useCallback(() => {
    const recognition = active.current;
    active.current = undefined;
    try { recognition?.abort(); } catch { /* The browser may have already ended the session. */ }
  }, []);

  const cancel = useCallback(() => {
    release();
    setPhase("idle");
    setError("");
  }, [release]);

  useLayoutEffect(() => {
    cancel();
    return release;
  }, [scope, enabled, cancel, release]);

  function toggle() {
    if (!Recognition || !enabled) return;
    if (active.current) {
      if (phase === "starting") {
        cancel();
      } else if (phase === "listening") {
        setPhase("stopping");
        try { active.current.stop(); } catch { cancel(); }
      }
      return;
    }

    setError("");
    try {
      const recognition = new Recognition();
      recognition.lang = "ru-RU";
      recognition.continuous = false;
      recognition.interimResults = false;
      recognition.onstart = () => {
        if (active.current === recognition) setPhase("listening");
      };
      recognition.onresult = ({ resultIndex, results }) => {
        if (active.current !== recognition) return;
        const text = Array.from(results).slice(resultIndex)
          .filter(result => result.isFinal)
          .map(result => result[0]?.transcript.trim()).filter(Boolean).join(" ");
        if (text) onTranscript(text);
      };
      recognition.onerror = ({ error: code }) => {
        if (active.current !== recognition) return;
        active.current = undefined;
        setPhase("idle");
        if (code !== "aborted") setError(errors[code] ?? genericError);
      };
      recognition.onend = () => {
        if (active.current !== recognition) return;
        active.current = undefined;
        setPhase("idle");
      };
      active.current = recognition;
      setPhase("starting");
      recognition.start();
    } catch (failure) {
      cancel();
      setError(failure instanceof DOMException && failure.name === "NotAllowedError"
        ? errors["not-allowed"] : genericError);
    }
  }

  return { supported: Boolean(Recognition), phase, error, cancel, toggle };
}
