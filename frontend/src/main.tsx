import { useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import "../../app/dispatch.css";
import "../../app/workspace.css";
import "./layout.css";
import {
  Context,
  pages,
  stamp,
  type Action,
  type Data,
  type RequestBody,
  type Mode,
  type Page,
  type Details,
  type Entry,
  type EvidenceResult,
} from "./shared";
import { Overview } from "./Overview";
import { Queue } from "./Queue";
import { Performance, Sellers, Copilot } from "./Insights";
import { Terminal, useKonami } from "./Terminal";

const mode: Mode =
  new URLSearchParams(location.search).get("mode") === "history"
    ? "history"
    : "demo";
const labels = { demo: "Synthetic demo", history: "Historical replay" };
const titles = {
  Overview: "Morning overview",
  "Risk queue": "Risk queue",
  Sellers: "Seller intelligence",
  Copilot: "AI copilot",
  Performance: "Model & AI performance",
};
const slug = (page: string) => page.toLowerCase().replace(" ", "-");
const route = () =>
  pages.find((p) => "#" + slug(p) === location.hash) ?? "Overview";
const switchMode = (next: string) =>
  location.assign("?mode=" + next + location.hash);

async function request(
  body: RequestBody,
  controller: AbortController,
): Promise<Data> {
  const response = await fetch("/workspace", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal: AbortSignal.any([controller.signal, AbortSignal.timeout(30000)]),
  });
  if (!response.ok) throw Error("Cannot load workspace");
  return response.json();
}

function App() {
  const [data, setData] = useState<Data | null>(null);
  const [failed, setFailed] = useState(false);
  const [pending, setPending] = useState<Data["scope"] | null>(null);
  const [busy, setBusy] = useState(false);
  const [page, setPage] = useState<Page>(route);
  const [terminal, setTerminal] = useState(false);
  const [rank, setRank] = useState(1);
  const [earlier, setEarlier] = useState<string | null>(null);
  const [details, setDetails] = useState<Details | null>(null);
  const [policy, setPolicy] = useState<EvidenceResult | null>(null);
  const [brief, setBrief] = useState<EvidenceResult | null>(null);
  const [history, setHistory] = useState<Entry[]>([]);
  const [reviewed, setReviewed] = useState(() => new Set<string>());
  const current = useRef<AbortController | null>(null);
  const retrySwitch = useRef(false);
  const retryScope = useRef<Data["scope"] | undefined>(undefined);
  const start = useCallback(() => {
    current.current?.abort();
    const controller = new AbortController();
    current.current = controller;
    setBusy(true);
    return controller;
  }, []);
  const resetOrder = () => {
    setDetails(null);
    setPolicy(null);
  };
  const selectRank = useCallback((value: number) => {
    resetOrder();
    setRank(value);
  }, []);
  const fail = useCallback(() => {
    setFailed(true);
    setBusy(false);
    setTerminal(false);
    setData(null);
    setPending(null);
    resetOrder();
    setBrief(null);
    setHistory([]);
    setReviewed(new Set());
    setPage(route());
  }, []);
  const load = useCallback(
    async (scope?: Data["scope"], switchRun = false) => {
      const controller = start();
      retrySwitch.current = switchRun;
      retryScope.current = scope;
      setFailed(false);
      setPending(scope ?? null);
      resetOrder();
      setBrief(null);
      setHistory([]);
      setReviewed(new Set());
      setPage(route());
      try {
        const snapshot = await request(
          { mode, scope, switch_run: switchRun ? true : null },
          controller,
        );
        if (controller.signal.aborted) return;
        retrySwitch.current = false;
        retryScope.current = snapshot.scope;
        setData(snapshot);
        setRank(1);
        setEarlier(snapshot.earlierDates.at(-1) ?? null);
        setPending(null);
        setBusy(false);
      } catch {
        if (!controller.signal.aborted) fail();
      }
    },
    [start, fail],
  );
  useEffect(() => {
    void load();
    return () => current.current?.abort();
  }, [load]);
  const change = useCallback(
    (changes: Partial<Data["scope"]>) => {
      if (data)
        void load(
          { ...(pending ?? data.scope), ...changes },
          changes.run_id !== undefined,
        );
    },
    [load, data, pending],
  );
  const sellerName = useCallback(
    (id: string | null) => {
      const sellers = [
        ...new Set(data?.orders.map((o) => o.seller_id).filter(Boolean)),
      ];
      return id ? "Seller " + (sellers.indexOf(id) + 1) : "Unassigned";
    },
    [data],
  );
  const exit = useCallback(() => {
    setTerminal(false);
    window.scrollTo(0, 0);
  }, []);
  const enter = useCallback(() => {
    setTerminal(true);
    window.scrollTo(0, 0);
  }, []);
  useKonami(!!data && !terminal && !busy && page !== "Order", enter);

  const navigate = useCallback(
    (next: Page) => {
      if (!pending) {
        current.current?.abort();
        setBusy(false);
      }
      setTerminal(false);
      setPage(next);
      if (next !== "Order" && !(page === "Order" && next === "Risk queue"))
        window.scrollTo(0, 0);
    },
    [page, pending],
  );
  useEffect(() => {
    function pop() {
      navigate(route());
    }
    window.addEventListener("hashchange", pop);
    return () => window.removeEventListener("hashchange", pop);
  }, [navigate]);
  function go(next: Page) {
    const hash = "#" + slug(next === "Order" ? "Risk queue" : next);
    if (location.hash !== hash) window.history.pushState(null, "", hash);
    navigate(next);
  }
  if (failed)
    return (
      <main className="minimal">
        <div className="title">
          <h1>Fulfilment</h1>
        </div>
        <p role="alert" className="status">
          {labels[mode]} unavailable. Check the local service and try again.
        </p>
        <div className="tools">
          <button
            className="outline"
            onClick={() => load(retryScope.current, retrySwitch.current)}
          >
            Retry
          </button>
          <button onClick={() => load()}>Reset selection</button>
          {mode === "history" && (
            <button onClick={() => switchMode("demo")}>
              Open synthetic demo
            </button>
          )}
        </div>
      </main>
    );
  if (!data)
    return (
      <div className="minimal">
        <p className="title" role="status">
          Loading {labels[mode].toLowerCase()}…
        </p>
      </div>
    );
  const snapshot = data;
  const scope = pending ?? data.scope;
  async function ask(action: Action, selected = rank) {
    const controller = start();
    try {
      const response = await request(
        {
          mode,
          action,
          scope: snapshot.scope,
          signature: snapshot.signature,
          rank: snapshot.orders.length ? selected : null,
          earlier,
        },
        controller,
      );
      if (controller.signal.aborted) return;
      const result = response.result;
      if (!result || response.signature !== snapshot.signature)
        throw Error("Stale response");
      if ("seller" in result) setDetails(result);
      else if (action === "brief") setBrief(result);
      else if (action !== "details") {
        if (action === "policy") setPolicy(result);
        if (page === "Copilot")
          setHistory((previous) => [
            { kind: action, rank: selected, result },
            ...previous.slice(0, 9),
          ]);
      }
      setBusy(false);
    } catch {
      if (!controller.signal.aborted) fail();
    }
  }
  function open(selected: number) {
    resetOrder();
    setRank(selected);
    go("Order");
    void ask("details", selected);
  }
  const section = page === "Order" ? "Risk queue" : page;
  return (
    <Context.Provider
      value={{
        page,
        data,
        rank,
        earlier,
        details,
        brief,
        policy,
        history,
        busy,
        sellerName,
        ask,
        change,
        open,
        go,
        setRank: selectRank,
        setEarlier: (value) => {
          resetOrder();
          setEarlier(value);
        },
      }}
    >
      {terminal ? (
        <div inert={!!pending}>
          <Terminal exit={exit} reviewed={reviewed} />
        </div>
      ) : (
        <div className="minimal">
          <header>
            <button className="brand" onClick={() => go("Overview")}>
              <svg
                width="24"
                height="24"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M2 7 12 2 22 7V17L12 22 2 17Z M2 7 12 12 22 7M12 12V22M7 4.5 17 9.5V14" />
              </svg>
              Fulfilment
            </button>
            <nav aria-label="Workspace">
              {pages.map((p) => (
                <button
                  key={p}
                  aria-current={section === p ? "page" : undefined}
                  onClick={() => go(p)}
                >
                  {p}
                </button>
              ))}
            </nav>
            <div className="source">
              {data.available_modes.length > 1 ? (
                <select
                  aria-label="Data source"
                  value={mode}
                  onChange={(e) => switchMode(e.target.value)}
                >
                  {data.available_modes.map((m) => (
                    <option key={m} value={m}>
                      {labels[m]}
                    </option>
                  ))}
                </select>
              ) : (
                data.source
              )}
            </div>
          </header>
          <div className="title split">
            <h1>{titles[section]}</h1>
            {section !== "Performance" && (
              <div className="tools">
                {scope.capacity !== 100 && (
                  <button onClick={() => go("Risk queue")}>
                    {scope.capacity} slots · scenario
                  </button>
                )}
                {data.runs.length > 1 && (
                  <select
                    aria-label="Run"
                    value={scope.run_id}
                    onChange={(e) => change({ run_id: e.target.value })}
                  >
                    {data.runs.map((r) => (
                      <option key={r}>{r}</option>
                    ))}
                  </select>
                )}
                <select
                  id="strategy"
                  aria-label="Ranking strategy"
                  value={scope.strategy}
                  onChange={(e) =>
                    change({
                      strategy:
                        e.target.value === "deadline"
                          ? "deadline"
                          : "milestone",
                    })
                  }
                >
                  <option value="deadline">Deadline-first</option>
                  <option value="milestone">Milestones</option>
                </select>
                <select
                  id="morning"
                  aria-label="Morning"
                  value={scope.cutoff}
                  onChange={(e) => change({ cutoff: e.target.value })}
                >
                  {data.dates.map((d) => (
                    <option key={d} value={d}>
                      {stamp(d)}
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>
          <main key={section} aria-busy={busy}>
            {pending ? (
              <div className="empty" role="status">
                Loading morning data…
              </div>
            ) : section === "Overview" ? (
              <Overview />
            ) : section === "Risk queue" ? (
              <Queue />
            ) : section === "Sellers" ? (
              <Sellers />
            ) : section === "Copilot" ? (
              <Copilot />
            ) : (
              <Performance />
            )}
          </main>
        </div>
      )}
      {busy && (!pending || terminal) && (
        <div className="progress" role="status" aria-label="Loading evidence" />
      )}
    </Context.Provider>
  );
}
createRoot(document.getElementById("workspace")!).render(<App />);
