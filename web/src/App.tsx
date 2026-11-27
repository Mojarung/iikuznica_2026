import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { Moon, Sun, ChevronDown } from "lucide-react";
import { api, type FleetSummary, type Profile } from "./api";
import { Mechanic } from "./Mechanic";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuLabel, DropdownMenuRadioGroup,
  DropdownMenuRadioItem, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Skeleton } from "@/components/ui/skeleton";
import { useMediaQuery } from "@/lib/useMediaQuery";
import "./components.css";
import "./garage.css";

const Fleet = lazy(() => import("./Fleet").then(module => ({ default: module.Fleet })));

type Workspace = "mechanic" | "fleet";
const roles = { mechanic: "Механик", chief: "Главный механик" };
const roleDescription = { mechanic: "Смотрит проверки и оформляет заявки", chief: "Следит за парком и управляет карантином" };

function workspaceFromUrl(): Workspace {
  return new URLSearchParams(window.location.search).get("view") === "fleet" ? "fleet" : "mechanic";
}

type Theme = "system" | "light" | "dark";
const themeKey = "mechanic-theme";

function preferredTheme(): Theme {
  try {
    const value = localStorage.getItem(themeKey);
    if (value === "light" || value === "dark") return value;
  } catch {
    // The theme switch still works in the current tab when storage is unavailable.
  }
  return "system";
}

function ThemeToggle() {
  const [theme, setTheme] = useState(preferredTheme);
  const systemDark = useMediaQuery("(prefers-color-scheme: dark)");
  const dark = theme === "dark" || (theme === "system" && systemDark);
  const Appearance = dark ? Sun : Moon;

  useEffect(() => {
    const root = document.documentElement;
    root.classList.toggle("dark", dark);
    root.classList.toggle("light", !dark);
    root.style.colorScheme = dark ? "dark" : "light";
  }, [dark]);

  useEffect(() => {
    const sync = (event: StorageEvent) => {
      if (event.key === themeKey || event.key === null) setTheme(preferredTheme());
    };
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, []);

  function toggleTheme() {
    const value = dark ? "light" : "dark";
    setTheme(value);
    try { localStorage.setItem(themeKey, value); } catch { /* Continue with the in-memory choice. */ }
  }

  return <Button variant="outline" size="icon" className="header-icon" aria-label="Тёмная тема"
    aria-pressed={dark} title={dark ? "Включить светлую тему" : "Включить тёмную тему"} onClick={toggleTheme}>
    <Appearance aria-hidden="true"/>
  </Button>;
}

export function App() {
  const [profile, setProfile] = useState<Profile>(() =>
    sessionStorage.getItem("mechanic-profile") === "chief" ? "chief" : "mechanic"
  );
  const [view, setView] = useState(workspaceFromUrl);
  const [fleetVisited, setFleetVisited] = useState(view === "fleet");
  const [requested, requestProfile] = useState(profile);
  const [retry, setRetry] = useState(0);
  const activeProfile = useRef(profile);
  const fleetReload = useRef<AbortController | null>(null);
  const [summary, setSummary] = useState<FleetSummary>();
  const [loadError, setLoadError] = useState("");
  const [loading, setLoading] = useState(true);
  const [selection, setSelection] = useState<{ vehicleId: string; sessionId: string; nonce: number }>();
  const reloadFleet = useCallback(async () => {
    fleetReload.current?.abort();
    const controller = new AbortController();
    fleetReload.current = controller;
    setLoadError("");
    try {
      const result = await api<FleetSummary>(profile, "/fleet", { signal: controller.signal });
      if (!controller.signal.aborted && activeProfile.current === profile) setSummary(result);
    } catch (error) {
      if (!controller.signal.aborted && activeProfile.current === profile) setLoadError((error as Error).message);
    } finally {
      if (fleetReload.current === controller) fleetReload.current = null;
    }
  }, [profile]);

  useEffect(() => {
    const controller = new AbortController();
    setLoadError("");
    setLoading(true);
    api<FleetSummary>(requested, "/fleet", {signal: controller.signal}).then(result => {
      if (controller.signal.aborted) return;
      if (activeProfile.current !== requested) {
        fleetReload.current?.abort();
        setSelection(undefined);
      }
      activeProfile.current = requested;
      setSummary(result);
      setProfile(requested);
      sessionStorage.setItem("mechanic-profile", requested);
    }).catch(error => {
      if (!controller.signal.aborted) setLoadError(error.message);
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [requested, retry]);

  useEffect(() => () => fleetReload.current?.abort(), []);
  useEffect(() => {
    const onHistory = () => {
      const workspace = workspaceFromUrl();
      setView(workspace);
      if (workspace === "fleet") setFleetVisited(true);
    };
    window.addEventListener("popstate", onHistory);
    return () => window.removeEventListener("popstate", onHistory);
  }, []);

  function openWorkspace(workspace: Workspace) {
    if (workspace === view) return;
    const url = new URL(window.location.href);
    if (workspace === "fleet") {
      url.searchParams.set("view", "fleet");
      setFleetVisited(true);
    } else {
      url.searchParams.delete("view");
    }
    url.hash = "";
    window.history.pushState(null, "", url);
    setView(workspace);
  }

  return <>
    <a className="skip-link" href="#main-content">К рабочему месту</a>
    <header className="garage-top">
      <div className="garage-shell">
        <div className="garage-brand">
          <img src="/neurodvs-mark.svg" width="28" height="28" alt="НейроДВС"/>
          <span>Цифровой механик</span>
        </div>
        <nav className="garage-nav" aria-label="Разделы">
          <Button variant="ghost" aria-current={view === "mechanic" ? "page" : undefined} onClick={() => openWorkspace("mechanic")}>
            Диагностика
          </Button>
          <Button variant="ghost" aria-current={view === "fleet" ? "page" : undefined} onClick={() => openWorkspace("fleet")}>
            Парк
          </Button>
        </nav>
        <div className="header-actions">
          <ThemeToggle />
          <DropdownMenu>
            <DropdownMenuTrigger render={<Button variant="outline" className="role-trigger" aria-label="Сменить роль" aria-busy={loading && requested !== profile} />}>
              <span>{roles[profile]}</span><ChevronDown className="role-chevron" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="role-menu min-w-48">
              <DropdownMenuRadioGroup value={profile} onValueChange={value => {
                const role = value as Profile;
                if (requested === role && profile !== role && loadError) setRetry(count => count + 1);
                requestProfile(role);
              }}>
                <DropdownMenuLabel>Роль</DropdownMenuLabel>
                {(Object.keys(roles) as Profile[]).map(role =>
                  <DropdownMenuRadioItem closeOnClick key={role} value={role} aria-label={roles[role]} aria-describedby={`role-help-${role}`}>
                    <span><strong>{roles[role]}</strong><small id={`role-help-${role}`}>{roleDescription[role]}</small></span>
                  </DropdownMenuRadioItem>)}
              </DropdownMenuRadioGroup>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>
    </header>
    <main id="main-content" className="garage-canvas" tabIndex={-1}>
      {loadError && <Alert variant="destructive" role="alert" className="workspace-alert">
        <AlertDescription>{loadError}</AlertDescription>
        <Button variant="outline" onClick={() => setRetry(value => value + 1)}>Повторить</Button>
      </Alert>}
      {loading && requested !== profile && <p className="muted workspace-alert" role="status">Переключаем роль…</p>}
      {!summary && !loadError && <div className="workspace-loading" role="status" aria-label="Загружаем парк">
        <p>Загружаем список машин…</p>
        <Skeleton className="h-10 w-56" /><Skeleton className="h-72 w-full" />
      </div>}
      {summary && <>
        <div hidden={view !== "mechanic"}>
          <Mechanic key={profile} profile={profile} vehicles={summary.vehicles} active={view === "mechanic"} selection={selection}/>
        </div>
        {fleetVisited && <div hidden={view !== "fleet"}>
          <Suspense fallback={<Skeleton className="h-72 w-full" aria-label="Загружаем реестр" role="status" />}>
            <Fleet key={profile} profile={profile} summary={summary} reload={reloadFleet} active={view === "fleet"}
              openCheck={(vehicleId, sessionId) => {
                setSelection(current => ({ vehicleId, sessionId, nonce: (current?.nonce ?? 0) + 1 }));
                openWorkspace("mechanic");
              }}/>
          </Suspense>
        </div>}
      </>}
    </main>
  </>;
}
