import { Evidence, Icon, useWorkspace } from "./shared";
import { QueueTable } from "./Queue";

const fmt = (n: number) => n.toLocaleString("en-GB");
export function Overview() {
  const {
    data: { summary, orders, comparison },
    go,
    ask,
    busy,
    brief,
  } = useWorkspace();
  const { selected, eligible } = summary;
  if (!eligible)
    return (
      <p className="empty">
        No eligible orders at this cutoff. Choose another morning.
      </p>
    );
  const missing = orders.filter((o) => !o.handoff_at).length;
  return (
    <>
      <div className="hero">
        <div>
          <div className="value">
            {fmt(selected)} <span>/ {fmt(eligible)}</span>
          </div>
          <p className="muted">Orders selected from today’s eligible pool</p>
        </div>
        <div>
          <div className="meter" aria-hidden="true">
            <div style={{ width: (100 * selected) / eligible + "%" }} />
          </div>
          <div className="split">
            <span>{fmt(selected)} selected</span>
            <span className="muted">
              {fmt(eligible - selected)} outside the queue
            </span>
          </div>
        </div>
      </div>
      <div className="split hint">
        <span>
          {missing === selected ? "All" : fmt(missing) + " of"} {fmt(selected)}{" "}
          selected orders lack a handoff record.
        </span>
        <span className="muted">
          {fmt(comparison.shared_orders)} orders appear in both strategies.
        </span>
      </div>
      <div className="split section">
        <h2>First investigations</h2>
        <button onClick={() => go("Risk queue")}>
          Open queue <Icon from="→" to="⟶" />
        </button>
      </div>
      <QueueTable rows={orders.slice(0, 5)} />
      <div className="split section">
        <h2>Morning briefing</h2>
        <button
          data-do="brief"
          className="outline"
          aria-disabled={busy}
          onClick={() => {
            if (!busy) ask("brief");
          }}
        >
          {brief ? "Regenerate briefing" : "Generate morning briefing"}
        </button>
      </div>
      <div aria-live="polite">
        {brief ? (
          <Evidence result={brief} />
        ) : (
          <p className="sm">
            Generate a cited summary on demand with the offline provider.
          </p>
        )}
      </div>
    </>
  );
}
