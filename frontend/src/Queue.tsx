import { useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  useWorkspace,
  Icon,
  Evidence,
  stamp,
  promised,
  type Order,
} from "./shared";
import "./queue.css";

export function QueueTable({
  rows,
  full = false,
}: {
  rows: Order[];
  full?: boolean;
}) {
  const { open, busy, rank, page } = useWorkspace();
  return (
    <div className="order-list">
      <div className="scroll">
        <table aria-label="Selected orders">
          <thead>
            <tr>
              {[
                "Rank",
                "Order",
                "Promised by",
                "Last record",
                ...(full ? ["Reason"] : []),
                "Next check",
                "",
              ].map((h, i) => (
                <th key={i} scope="col">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((o) => (
              <tr
                key={o.rank}
                data-open={o.rank}
                aria-current={
                  page === "Order" && rank === o.rank ? "true" : undefined
                }
                className={
                  page === "Order" && rank === o.rank
                    ? "is-selected"
                    : undefined
                }
                onClick={(e) => {
                  if (
                    !(
                      e.target instanceof Element && e.target.closest("button")
                    ) &&
                    !busy
                  )
                    open(o.rank);
                }}
              >
                <td>{String(o.rank).padStart(2, "0")}</td>
                <td>
                  <button
                    className="alias"
                    disabled={busy}
                    aria-label={`Open order O${o.rank}`}
                    onClick={() => open(o.rank)}
                  >
                    O{o.rank}
                  </button>
                </td>
                <td>{promised(o.deadline)}</td>
                <td>{o.milestone}</td>
                {full && <td className="reason">{o.reason}</td>}
                <td>
                  {o.action === "Check the missing handoff with the seller."
                    ? "Check seller handoff"
                    : o.action}
                </td>
                <td>
                  <Icon from="›" to="→" />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function Queue() {
  const {
    data,
    page,
    rank,
    details,
    policy,
    sellerName,
    go,
    open,
    change,
    ask,
    busy,
  } = useWorkspace();
  const [filter, setFilter] = useState("");
  const [offset, setOffset] = useState(0);
  const [capacity, setCapacity] = useState(data.scope.capacity);
  const [closing, setClosing] = useState(false);
  const panel = useRef<HTMLDialogElement>(null);
  const queue = useRef<HTMLDivElement>(null);
  const originScroll = useRef(0);
  const wasShowing = useRef(false);
  const dismissTimer = useRef<ReturnType<typeof setTimeout> | undefined>(
    undefined,
  );
  const scopeKey = JSON.stringify(data.scope);
  useEffect(() => {
    setFilter("");
    setOffset(0);
    setCapacity(data.scope.capacity);
  }, [scopeKey, data.scope.capacity]);
  const showing = page === "Order";
  useLayoutEffect(() => {
    const dialog = panel.current;
    if (showing && dialog && !dialog.open) {
      originScroll.current = window.scrollY;
      wasShowing.current = true;
      dialog.showModal();
    }
    if (!showing) {
      dialog?.close();
      setClosing(false);
      if (wasShowing.current) {
        wasShowing.current = false;
        requestAnimationFrame(() => {
          if (!queue.current) return;
          window.scrollTo({ top: originScroll.current, behavior: "instant" });
          queue.current
            ?.querySelector<HTMLButtonElement>(`[data-open="${rank}"] .alias`)
            ?.focus({ preventScroll: true });
        });
      }
    }
    return () => {
      if (dismissTimer.current) clearTimeout(dismissTimer.current);
    };
  }, [showing]);
  useEffect(() => {
    if (!showing) return;
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = previous;
    };
  }, [showing]);
  const close = () => {
    if (closing) return;
    setClosing(true);
    dismissTimer.current = setTimeout(
      () => go("Risk queue"),
      window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 180,
    );
  };
  const matches = data.orders.filter((o) => !filter || o.milestone === filter);
  const safeOffset = Math.min(
    offset,
    Math.max(0, Math.ceil(matches.length / 15) - 1) * 15,
  );
  const selectedIndex = matches.findIndex((o) => o.rank === rank);
  const move = (direction: number) => {
    const next = matches[selectedIndex + direction];
    if (!next || closing) return;
    setOffset(Math.floor((selectedIndex + direction) / 15) * 15);
    panel.current
      ?.querySelector<HTMLButtonElement>(".back")
      ?.focus({ preventScroll: true });
    open(next.rank);
    panel.current?.scrollTo({ top: 0, behavior: "instant" });
  };
  useEffect(() => {
    if (!showing || closing || selectedIndex < 0) return;
    const selectedOffset = Math.floor(selectedIndex / 15) * 15;
    if (safeOffset !== selectedOffset) {
      setOffset(selectedOffset);
      return;
    }
    const row = queue.current?.querySelector<HTMLElement>(
      `[data-open="${rank}"]`,
    );
    const scroll = row?.closest<HTMLElement>(".scroll");
    if (!row || !scroll || !matchMedia("(min-width: 1100px)").matches) return;
    // Width changes during the transition can wrap milestones onto another line.
    function reveal() {
      const bounds = row!.getBoundingClientRect();
      const viewport = scroll!.getBoundingClientRect();
      if (bounds.bottom > viewport.bottom)
        scroll!.scrollTop += bounds.bottom - viewport.bottom;
      else if (bounds.top < viewport.top)
        scroll!.scrollTop -= viewport.top - bounds.top;
      const visible = row!.getBoundingClientRect();
      if (visible.bottom > innerHeight)
        window.scrollBy(0, visible.bottom - innerHeight + 12);
      else if (visible.top < 0) window.scrollBy(0, visible.top - 12);
    }
    const observer = new ResizeObserver(reveal);
    observer.observe(scroll);
    reveal();
    return () => observer.disconnect();
  }, [showing, closing, rank, safeOffset, selectedIndex]);
  const selected = data.orders.find((o) => o.rank === rank);
  const model = details?.explanation;
  return (
    <div ref={queue} className="queue-workspace">
      <div className="split hint">
        <form
          className="tools"
          onSubmit={(e) => {
            e.preventDefault();
            void change({ capacity });
          }}
        >
          <label htmlFor="queue-capacity">Capacity scenario</label>
          <input
            id="queue-capacity"
            type="number"
            required
            min={1}
            max={500}
            value={Number.isFinite(capacity) ? capacity : ""}
            onChange={(e) => setCapacity(e.currentTarget.valueAsNumber)}
          />
          <button className="outline" disabled={busy}>
            Apply
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => change({ capacity: 100 })}
          >
            Reset to 100
          </button>
        </form>
        <select
          aria-label="Filter current queue"
          value={filter}
          onChange={(e) => {
            setFilter(e.target.value);
            setOffset(0);
          }}
        >
          <option value="">All milestones</option>
          {[...new Set(data.orders.map((o) => o.milestone))].map((m) => (
            <option key={m}>{m}</option>
          ))}
        </select>
      </div>
      <p className="sm" aria-live="polite">
        {matches.length} of {data.orders.length} selected · Filters keep
        original ranks. Both rules select {data.summary.selected} orders, with{" "}
        {data.comparison.shared_orders} shared.
      </p>
      {data.orders.length ? (
        matches.length ? (
          <QueueTable rows={matches.slice(safeOffset, safeOffset + 15)} full />
        ) : (
          <div className="empty">No orders match this milestone.</div>
        )
      ) : (
        <div className="empty">
          No eligible orders at this cutoff. Choose another morning.
        </div>
      )}
      {matches.length > 15 && (
        <div className="split section" aria-label="Queue pagination">
          <button
            disabled={safeOffset === 0}
            onClick={() => setOffset(Math.max(0, safeOffset - 15))}
          >
            <Icon from="←" to="⟵" /> Previous
          </button>
          <span aria-live="polite">
            {safeOffset + 1}–{Math.min(safeOffset + 15, matches.length)} of{" "}
            {matches.length}
          </span>
          <button
            disabled={safeOffset + 15 >= matches.length}
            onClick={() => setOffset(safeOffset + 15)}
          >
            Next <Icon from="→" to="⟶" />
          </button>
        </div>
      )}
      <dialog
        ref={panel}
        className={`queue-panel${closing ? " is-closing" : ""}`}
        aria-labelledby="order-panel-title"
        onKeyDown={(e) => {
          if (
            e.altKey ||
            e.ctrlKey ||
            e.metaKey ||
            (e.target instanceof Element &&
              e.target.closest("input, textarea, select, [contenteditable]"))
          )
            return;
          if (e.key === "ArrowUp" || e.key === "ArrowDown") {
            e.preventDefault();
            move(e.key === "ArrowUp" ? -1 : 1);
          }
        }}
        onCancel={(e) => {
          e.preventDefault();
          close();
        }}
      >
        <div className="queue-panel-head split">
          <button className="back" onClick={close} autoFocus>
            <Icon from="←" to="⟵" /> Return to queue
          </button>
          <div className="queue-navigation">
            <button
              aria-label="Previous order"
              disabled={selectedIndex <= 0 || closing}
              onClick={() => move(-1)}
            >
              ↑
            </button>
            <button
              aria-label="Next order"
              disabled={
                selectedIndex < 0 ||
                selectedIndex >= matches.length - 1 ||
                closing
              }
              onClick={() => move(1)}
            >
              ↓
            </button>
            <span className="sm">Esc to close</span>
          </div>
        </div>
        <h2
          aria-live="polite"
          id="order-panel-title"
          className="queue-panel-title"
        >
          Order O{rank}
        </h2>
        {selected ? (
          <>
            <div className="grid" key={selected.rank}>
              <div className="stack">
                <h2>
                  Rank {selected.rank} · {selected.milestone}
                </h2>
                <p>{selected.reason}</p>
                <ol
                  className="delivery-timeline"
                  aria-label="Delivery timeline"
                >
                  {[
                    {
                      label: "Approved",
                      value: selected.approved_at,
                      kind: selected.approved_at ? "recorded" : "missing",
                    },
                    {
                      label: "Carrier handoff",
                      value: selected.handoff_at,
                      kind: selected.handoff_at ? "recorded" : "missing",
                    },
                    {
                      label: "Deadline (exclusive)",
                      value: selected.deadline,
                      kind: "deadline",
                    },
                  ].map((step, index) => (
                    <li
                      key={step.label}
                      className={step.kind}
                      style={{ animationDelay: `${index * 80}ms` }}
                    >
                      <span>{step.label}</span>
                      <small>{stamp(step.value)}</small>
                    </li>
                  ))}
                </ol>
                <p>
                  {selected.remaining_hours.toFixed(1)} hours left ·{" "}
                  {selected.seller_count} linked seller
                  {selected.seller_count === 1 ? "" : "s"}
                </p>
                {selected.seller_id && (
                  <button
                    className="outline"
                    disabled={busy}
                    onClick={() => go("Sellers")}
                  >
                    {sellerName(selected.seller_id)} ·{" "}
                    {details?.seller?.observed_deliveries ?? "Unknown"} observed
                    deliveries <Icon from="→" to="⟶" />
                  </button>
                )}
              </div>
              <div className="stack">
                <h2>Model factors</h2>
                {model?.status === "available" ? (
                  <>
                    <p>
                      Uncalibrated score {model.score.toFixed(4)} ·
                      Contributions in log-odds
                    </p>
                    {model.factors.map((f, index) => (
                      <p
                        className="risk-factor"
                        key={f.feature}
                        style={{ animationDelay: `${index * 65}ms` }}
                      >
                        {f.feature} · {f.contribution.toFixed(3)}
                        <br />
                        <span className="sm">{f.description}</span>
                      </p>
                    ))}
                  </>
                ) : (
                  <p className="muted">
                    {busy
                      ? "Loading order evidence…"
                      : "No model explanation for this snapshot. The queue uses SQL rankings."}
                  </p>
                )}
              </div>
            </div>
            <div className="band stack">
              <h2>Queue suggestion</h2>
              <p>{selected.action}</p>
              <p className="sm">
                This is not approval to contact anyone. A manual policy review
                takes priority.
              </p>
              <div className="actions">
                <button
                  className="outline"
                  disabled={busy}
                  onClick={() => ask("policy")}
                >
                  Check demo policy
                </button>
                <button
                  className="solid"
                  disabled={busy}
                  onClick={() => go("Copilot")}
                >
                  Investigate in Copilot <Icon from="→" to="⟶" />
                </button>
              </div>
              <Evidence result={policy} />
            </div>
          </>
        ) : (
          <div className="empty">No eligible order in this snapshot.</div>
        )}
      </dialog>
    </div>
  );
}
