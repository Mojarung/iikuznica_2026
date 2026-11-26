import { useReveal } from "./useReveal";
import { Icon } from "./Icon";
import { useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { api, type FleetSummary, type Profile } from "./api";
import { Fleet } from "./Fleet";
import { Mechanic } from "./Mechanic";
import "./components.css";
import "./garage.css";

type Workspace = "mechanic" | "fleet";

function App() {
  const [profile, setProfile] = useState<Profile>(() =>
    sessionStorage.getItem("mechanic-profile") === "chief" ? "chief" : "mechanic"
  );
  const [view, setView] = useState<Workspace>("mechanic");
  const workspace = useReveal<HTMLElement>(view + profile);
  const [requested, requestProfile] = useState(profile);
  const [retry, setRetry] = useState(0);
  const activeProfile = useRef(profile);
  const [summary, setSummary] = useState<FleetSummary>();
  const [loadError, setLoadError] = useState("");
  const [selection, setSelection] = useState<{ vehicleId: string; sessionId: string; nonce: number }>();
  const reloadFleet = useCallback(async (signal?: AbortSignal) => {
    setLoadError("");
    try {
      const result = await api<FleetSummary>(profile, "/fleet", { signal });
      if (!signal?.aborted && activeProfile.current === profile) setSummary(result);
    } catch (error) {
      if (!signal?.aborted && activeProfile.current === profile) setLoadError((error as Error).message);
    }
  }, [profile]);

  useEffect(() => {
    const controller = new AbortController();
    setLoadError("");
    api<FleetSummary>(requested, "/fleet", {signal: controller.signal}).then(result => {
      if (controller.signal.aborted) return;
      if (activeProfile.current !== requested) setSelection(undefined);
      activeProfile.current = requested;
      setSummary(result);
      setProfile(requested);
      sessionStorage.setItem("mechanic-profile", requested);
    }).catch(error => {
      if (!controller.signal.aborted) setLoadError(error.message);
    });
    return () => controller.abort();
  }, [requested, retry]);

  return <>
    <a className="skip-link" href="#main-content">К рабочему месту</a>
    <header className="garage-top">
      <div className="garage-shell">
        <div className="garage-brand"><span className="garage-emblem" aria-hidden="true"><img className="mechanic-mark" src="/mechanic-mark.png" alt=""/></span><span>Цифровой механик</span></div>
        <nav className="garage-nav ui-tabs" aria-label="Разделы">
          <button className="ui-tab" aria-current={view === "mechanic" ? "page" : undefined} onClick={() => setView("mechanic")}>
            <Icon name="pulse"/> Диагностика</button>
          <button className="ui-tab" aria-current={view === "fleet" ? "page" : undefined} onClick={() => setView("fleet")}>
            <Icon name="fleet"/> Парк</button>
        </nav>
        <button className="role-trigger" popoverTarget="role-switcher" aria-label="Сменить роль">
          <span className="role-avatar" aria-hidden="true"><img src={`/role-${profile}.png`} alt=""/></span>
          <span>{profile === "chief" ? "Главный механик" : "Механик"}</span><Icon name="down"/>
        </button>
        <div popover="auto" id="role-switcher" className="role-menu">
          {(["mechanic","chief"] as const).map(role => <button key={role} aria-pressed={profile === role}
            onClick={() => { requestProfile(role); document.getElementById("role-switcher")?.hidePopover(); }}>
            <img src={`/role-${role}.png`} alt=""/><span>{role === "chief" ? "Главный механик" : "Механик"}</span>{profile === role && <span aria-hidden="true">✓</span>}</button>)}
        </div>
      </div>
    </header>
    <main ref={workspace} id="main-content" className="garage-canvas">
      {loadError && <div className="alert" role="alert">
        <span>{loadError}</span><button className="secondary" onClick={() => setRetry(value => value + 1)}>Повторить</button>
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
