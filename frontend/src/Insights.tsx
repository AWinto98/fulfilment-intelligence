import { useEffect, useRef } from "react";
import { useWorkspace, Icon, day, Evidence } from "./shared";
import { QueueTable } from "./Queue";

const questions = {
  summary: "Summarise the queue",
  capacity: "What changes at 50 slots?",
  order: "Why this order?",
  trend: "Compare seller history",
  policy: "Check demo policy",
  draft: "Prepare a draft",
};
const rate = (value: number | null) =>
  value == null ? "Insufficient history" : `${(value * 100).toFixed(1)}%`;

function EarlierSelector() {
  const { data, earlier, setEarlier, busy } = useWorkspace();
  return data.earlierDates.length ? (
    <label>
      Compare with &nbsp;
      <select
        id="earlier"
        aria-label="Earlier morning"
        disabled={busy}
        value={earlier ?? ""}
        onChange={(event) => setEarlier(event.target.value)}
      >
        {data.earlierDates.map((date) => (
          <option key={date} value={date}>
            {day(date)}
          </option>
        ))}
      </select>
    </label>
  ) : (
    <span className="sm">No earlier morning available.</span>
  );
}

export function Sellers() {
  const { data, rank, earlier, details, sellerName, setRank, ask, busy } =
    useWorkspace();
  const sellers = [
    ...new Set(
      data.orders
        .map((order) => order.seller_id)
        .filter((id): id is string => Boolean(id)),
    ),
  ];
  const id =
    data.orders.find((order) => order.rank === rank)?.seller_id || sellers[0];
  const rows = data.orders.filter((order) => order.seller_id === id);
  const sellerRank = rows[0]?.rank;
  const askRef = useRef(ask);
  askRef.current = ask;
  useEffect(() => {
    if (sellerRank == null) return;
    if (!data.orders.find((order) => order.rank === rank)?.seller_id) {
      setRank(sellerRank);
      return;
    }
    void askRef.current("details");
  }, [
    rank,
    earlier,
    sellerRank,
    data.scope.run_id,
    data.scope.cutoff,
    data.scope.strategy,
    data.scope.capacity,
    setRank,
  ]);
  if (!data.orders.length)
    return (
      <div className="empty">
        No eligible orders at this cutoff. Choose another morning.
      </div>
    );
  if (!id) return <p>No representative seller available.</p>;
  const seller = details?.seller;
  const prior = details?.earlier;
  return (
    <>
      <div className="tools">
        <select
          id="seller"
          aria-label="Seller"
          value={id}
          disabled={busy}
          onChange={(event) => {
            const order = data.orders.find(
              (row) => row.seller_id === event.target.value,
            );
            if (order) setRank(order.rank);
          }}
        >
          {sellers.map((sellerId) => (
            <option key={sellerId} value={sellerId}>
              {sellerName(sellerId)}
            </option>
          ))}
        </select>
        <EarlierSelector />
        <button
          className="outline"
          disabled={busy}
          onClick={() => void ask("details")}
        >
          Load history
        </button>
      </div>
      <div className="grid band">
        <div className="stack">
          <h2>{sellerName(id)}</h2>
          {seller ? (
            <>
              <div className="number">{rate(seller.late_share)}</div>
              <p>
                Observed late share · {seller.observed_deliveries} deliveries
                <br />
                Marketplace · {rate(seller.market_share_late)}
              </p>
              <p className="sm">
                Minimum sample {seller.minimum_sample} deliveries.{" "}
                {seller.representative_orders} eligible orders assigned to this
                seller.
              </p>
            </>
          ) : (
            <p className="muted">
              Select a seller to load observed performance.
            </p>
          )}
        </div>
        <div className="stack">
          <h2>Earlier snapshot</h2>
          {prior ? (
            <>
              <p>
                {day(prior.cutoff)} · {prior.observed_deliveries} observed
                deliveries · {rate(prior.late_share)}
              </p>
              <p>
                {seller?.late_share != null && prior.late_share != null
                  ? `${((seller.late_share - prior.late_share) * 100).toFixed(1)} percentage points change`
                  : "Too few observations to compare rates."}
              </p>
              <p className="sm">
                Cumulative histories overlap. Changes do not establish a cause.
              </p>
            </>
          ) : (
            <p className="muted">No comparable seller history loaded.</p>
          )}
        </div>
      </div>
      <div className="section split">
        <h2>{rows.length} selected orders</h2>
        <span className="sm">
          {rows.filter((order) => order.seller_count > 1).length} with multiple
          sellers
        </span>
      </div>
      <QueueTable rows={rows} />
    </>
  );
}

export function Copilot() {
  const { data, rank, setRank, ask, open, history, busy } = useWorkspace();
  const kinds = data.orders.length
    ? (["summary", "capacity", "order", "policy", "trend", "draft"] as const)
    : (["summary", "capacity"] as const);
  return (
    <div className="reading stack">
      <p className="muted">
        Guided offline investigations · Configuration C · Human review required
      </p>
      <div className="tools">
        {data.orders.length > 0 && (
          <select
            id="rank"
            aria-label="Order"
            value={rank}
            disabled={busy}
            onChange={(event) => setRank(Number(event.target.value))}
          >
            {data.orders.map((order) => (
              <option key={order.rank} value={order.rank}>
                Order O{order.rank}
              </option>
            ))}
          </select>
        )}
        <EarlierSelector />
      </div>
      <div className="actions">
        {kinds.map((kind) => (
          <button
            className="outline"
            disabled={busy}
            key={kind}
            onClick={() => void ask(kind)}
          >
            {questions[kind]}
          </button>
        ))}
      </div>
      <p className="sm">
        Drafts stay here. Nothing is sent. Changing the morning, rule or
        capacity clears the conversation.
      </p>
      {history.map((item, index) => (
        <div className="band" key={index}>
          <div className="split">
            <h3>{questions[item.kind]}</h3>
            {!["summary", "capacity"].includes(item.kind) && (
              <button disabled={busy} onClick={() => open(item.rank)}>
                Open O{item.rank} <Icon from="→" to="⟶" />
              </button>
            )}
          </div>
          {item.kind === "trend" && (
            <p className="sm">
              S1 refers to the representative seller for O{item.rank} in this
              investigation.
            </p>
          )}
          <Evidence result={item.result} />
        </div>
      ))}
    </div>
  );
}

export function Performance() {
  const { data } = useWorkspace();
  const scores = data.evaluation;
  const models = [
    ["Deadline-first", "1,640", "39 h", "81.6%"],
    ["XGBoost", "1,591", "39 h", "73.8%"],
    ["Milestones", "405", "183 h", "85.3%"],
  ];
  const configs = [
    "Supplied summary",
    "Operational tools",
    "Tools + policy",
    "Additional verification",
  ];
  return (
    <div className="stack">
      <h2>Historical queue comparison</h2>
      <p className="muted">
        2 Apr – 1 Jul 2018 · 91 mornings · 100 slots per day · Daily re-entry
      </p>
      <div
        className="scroll"
        tabIndex={0}
        role="region"
        aria-label="Historical queue comparison"
      >
        <table>
          <thead>
            <tr>
              {[
                "Strategy",
                "Distinct late orders flagged",
                "Median notice",
                "Known outcomes",
              ].map((label) => (
                <th scope="col" key={label}>
                  {label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {models.map((model) => (
              <tr key={model[0]}>
                {model.map((value, index) => (
                  <td key={index}>{value}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>
        Deadline-first found 49 more confirmed late orders than XGBoost. These
        counts measure detection, not prevention.
      </p>
      <p className="sm">
        Source · Original held-out model card, reports/model-card.md. These
        outcomes are separate from the selected morning.
      </p>
      <div className="band stack">
        <h2>Offline investigation benchmark</h2>
        {scores ? (
          <>
            <p>
              90 frozen synthetic cases per configuration · 30 separate
              development cases
            </p>
            <div
              className="scroll"
              tabIndex={0}
              role="region"
              aria-label="Offline investigation benchmark"
            >
              <table>
                <thead>
                  <tr>
                    {[
                      "Configuration",
                      "Completed",
                      "Policy evidence",
                      "Fallbacks",
                      "Median / p95",
                    ].map((label) => (
                      <th scope="col" key={label}>
                        {label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {(["A", "B", "C", "D"] as const).map((key, index) => {
                    const score = scores[key];
                    return (
                      <tr key={key}>
                        <td>
                          {key} · {configs[index]}
                        </td>
                        <td>{score.success.join(" / ")}</td>
                        <td>{score.policy.join(" / ")}</td>
                        <td>{score.fallback.join(" / ")}</td>
                        <td>
                          {
                            [
                              "0.644 / 0.859",
                              "1.549 / 3.352",
                              "2.143 / 3.769",
                              "2.933 / 5.291",
                            ][index]
                          }{" "}
                          ms
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <p>
              Configuration C missed 3 of 90 cases (3.3%). Two lacked policy
              evidence. One supplied a disputed citation. Keep a human reviewer.
            </p>
            <p className="sm">
              Source · reports/evaluation.md and verified evaluation.json.
              Scripted local replay. Live latency, tokens and cost unavailable.
            </p>
          </>
        ) : (
          <p>Verified AI results unavailable.</p>
        )}
      </div>
    </div>
  );
}
