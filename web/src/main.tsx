import { useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { api, type FleetSummary, type Profile } from "./api";
import { Fleet } from "./Fleet";
import { Mechanic } from "./Mechanic";
import "./styles.css";

type Workspace = "mechanic" | "fleet";

function App() {
  const [profile, setProfile] = useState<Profile>(() =>
    sessionStorage.getItem("mechanic-profile") === "chief" ? "chief" : "mechanic"
  );
  const [view, setView] = useState<Workspace>("mechanic");
  const [summary, setSummary] = useState<FleetSummary>();
  const [loadError, setLoadError] = useState("");
  const [selection, setSelection] = useState<{ vehicleId: string; sessionId: string; nonce: number }>();
  const reloadFleet = useCallback(async (signal?: AbortSignal) => {
    setLoadError("");
    try {
      const result = await api<FleetSummary>(profile, "/fleet", { signal });
      if (!signal?.aborted) setSummary(result);
    } catch (error) {
      if (!signal?.aborted) setLoadError((error as Error).message);
    }
  }, [profile]);

  useEffect(() => {
    const controller = new AbortController();
    void reloadFleet(controller.signal);
    return () => controller.abort();
  }, [reloadFleet]);

  function changeProfile(next: Profile) {
    if (next === profile) return;
    sessionStorage.setItem("mechanic-profile", next);
    setSelection(undefined);
    setSummary(undefined);
    setProfile(next);
  }

  return <>
    <a className="skip-link" href="#main-content">К рабочему месту</a>
    <header className="masthead">
      <div className="masthead-inner">
        <div className="brand"><span className="brand-mark" aria-hidden="true"><i/><i/><i/><i/><i/></span>
          <span>Цифровой механик</span>
        </div>
        <nav className="workspace-nav" aria-label="Разделы">
          <button type="button" aria-current={view === "mechanic" ? "page" : undefined}
            onClick={() => setView("mechanic")}>Диагностика</button>
          <button type="button" aria-current={view === "fleet" ? "page" : undefined}
            onClick={() => setView("fleet")}>Парк</button>
        </nav>
        <div className="profiles" role="group" aria-label="Демонстрационный профиль">
          <button type="button" aria-pressed={profile === "mechanic"}
            onClick={() => changeProfile("mechanic")}>Механик</button>
          <button type="button" aria-pressed={profile === "chief"}
            onClick={() => changeProfile("chief")}>Главный механик</button>
        </div>
      </div>
    </header>
    <main id="main-content" className="page-shell">
      {loadError && <div className="alert" role="alert">
        <span>{loadError}</span><button className="secondary" onClick={() => void reloadFleet()}>Повторить</button>
      </div>}
      {!summary && !loadError && <p role="status">Загружаем парк…</p>}
      {summary && <>
        <div hidden={view !== "mechanic"}>
          <Mechanic key={profile} profile={profile} vehicles={summary.vehicles} selection={selection}/>
        </div>
        {view === "fleet" && <Fleet key={profile} profile={profile} summary={summary} reload={reloadFleet}
          openCheck={(vehicleId, sessionId) => {
            setSelection((current) => ({ vehicleId, sessionId, nonce: (current?.nonce ?? 0) + 1 }));
            setView("mechanic");
          }}/>}
      </>}
    </main>
  </>;
}

createRoot(document.getElementById("root")!).render(<App />);
