// All dynamic strings entering HTML pass through esc. Dates are dataset wall time.
const esc = (value) =>
  String(value ?? "—").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const fmt = (value) => Number(value).toLocaleString("en-GB");
const rate = (x) =>
  x == null ? "Insufficient history" : (x * 100).toFixed(1) + "%";
const day = (iso) =>
  new Date(iso.slice(0, 10) + "T00:00:00Z").toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
const stamp = (iso) =>
  iso ? day(iso) + " · " + iso.slice(11, 16) : "No record";
const promised = (iso) =>
  day(new Date(Date.parse(iso + "Z") - 1).toISOString());
const selectBox = (id, label, values, current, format = String) =>
  `<select id="${id}" aria-label="${label}">${values
    .map(
      (v) =>
        `<option value="${esc(v)}" ${v === current ? "selected" : ""}>${esc(format(v))}</option>`,
    )
    .join("")}</select>`;
// Layer both glyphs in the same slot so even quick reversals keep their position.
function iconPair(from, to) {
  return `<span class="icon-pair" aria-hidden="true"><i>${esc(from)}</i><i>${esc(to)}</i></span>`;
}
const arrowLabel = label => esc(label).replace(/[←→]/g, arrow =>
  arrow === "←" ? iconPair("←", "⟵") : iconPair("→", "⟶"),
);
const button = (key, label, style = "outline") =>
  `<button class="${style}" data-do="${key}">${arrowLabel(label)}</button>`;
const table = (heads, rows) =>
  `<div class="scroll"><table><thead><tr>${heads.map((h) => "<th>" + h + "</th>").join("")}</tr></thead><tbody>${rows}</tbody></table></div>`;
const logo =
  '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" aria-hidden="true"><path d="M2 7 12 2 22 7V17L12 22 2 17Z M2 7 12 12 22 7M12 12V22M7 4.5 17 9.5V14"/></svg>';
const questions = {
  summary: "Summarise the queue",
  capacity: "What changes at 50 slots?",
  order: "Why this order?",
  trend: "Compare seller history",
  policy: "Check demo policy",
  draft: "Prepare a draft",
  brief: "Generate morning briefing",
};
function evidence(result) {
  if (!result) return "";
  return `<article class="status stack">
    ${result.status === "ok" ? "" : "<strong>Incomplete evidence · review limitations</strong>"}
    ${result.draft ? "<strong>Internal draft · nothing sent</strong><p>Based on queue routing only. Check the applicable policy before any contact. A manual review decision takes priority over this draft.</p>" : ""}
    ${result.findings.map((f) => `<div class="fact">${esc(f.text)}<br><code>${esc(f.id)}</code></div>`).join("")}
    <details ${result.status === "ok" ? "" : "open"}><summary>${iconPair("›", "⌄")} Evidence and limitations</summary>
    <p>${esc(result.calls.join(" · ") || "Morning snapshot")}</p>
    ${result.limitations.map((t) => '<p class="sm">' + esc(t) + "</p>").join("")}</details></article>`;
}
function performance(scores) {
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
  return `<div class="stack"><h2>Historical queue comparison</h2>
    <p class="muted">2 Apr – 1 Jul 2018 · 91 mornings · 100 slots per day · Daily re-entry</p>
    ${table(["Strategy", "Distinct late orders flagged", "Median notice", "Known outcomes"], models.map((m) => "<tr>" + m.map((v) => "<td>" + v + "</td>").join("") + "</tr>").join(""))}
    <p>Deadline-first found 49 more confirmed late orders than XGBoost. These counts measure detection, not prevention.</p>
    <p class="sm">Source · Original held-out model card, reports/model-card.md. These outcomes are separate from the selected morning.</p>
    <div class="band stack"><h2>Offline investigation benchmark</h2>
    ${
      scores
        ? `<p>90 frozen synthetic cases per configuration · 30 separate development cases</p>
    ${table(
      [
        "Configuration",
        "Completed",
        "Policy evidence",
        "Fallbacks",
        "Median / p95",
      ],
      configs
        .map((c, i) => {
          const s = scores["ABCD"[i]];
          return `<tr><td>${"ABCD"[i]} · ${c}</td><td>${s.success.join(" / ")}</td><td>${s.policy.join(" / ")}</td><td>${s.fallback.join(" / ")}</td><td>${["0.644 / 0.859", "1.549 / 3.352", "2.143 / 3.769", "2.933 / 5.291"][i]} ms</td></tr>`;
        })
        .join(""),
    )}
    <p>Configuration C missed 3 of 90 cases (3.3%). Two lacked policy evidence. One supplied a disputed citation. Keep a human reviewer.</p>
    <p class="sm">Source · reports/evaluation.md and verified evaluation.json. Scripted local replay. Live latency, tokens and cost unavailable.</p>`
        : "<p>Verified AI results unavailable.</p>"
    }
    </div></div>`;
}

export default function ({ parentElement, data, setTriggerValue }) {
  const root = parentElement.querySelector("#workspace");
  // Streamlit can update a mounted component without unmounting the old render.
  const owner = Symbol.for("fulfilment.keyboard");
  document[owner]?.();
  root.inert = false;
  root.removeAttribute("aria-busy");
  root.onclick = root.onchange = null;
  root.className = "";
  if (data.error) {
    root.innerHTML =
      '<div class="minimal"><h1 class="title">Fulfilment</h1><p class="status">' +
      esc(data.error) +
      "</p>" +
      button("retry", "Retry") +
      "</div>";
    root.querySelector("button").onclick = () => setTriggerValue("request", {});
    return;
  }
  const { scope, orders, summary, comparison, answers, ui } = data;
  let busy = false,
    cleanup,
    pattern = "",
    filter = "",
    offset = 0;
  const sellers = [...new Set(orders.map((o) => o.seller_id).filter(Boolean))];
  const sellerName = (id) =>
    id ? "Seller " + (sellers.indexOf(id) + 1) : "Unassigned";
  const reviewed = new Set();
  const selected = () => orders[ui.rank - 1];
  const missing = orders.filter((o) => !o.handoff_at).length;
  const empty =
    '<div class="empty">No eligible orders at this cutoff. Choose another morning.</div>';
  const current = (k) =>
    answers[k]?.rank === ui.rank && answers[k].earlier === ui.earlier
      ? answers[k].result
      : null;
  function send(action, changes = {}) {
    if (busy) return;
    busy = true;
    root.inert = true;
    root.setAttribute("aria-busy", "true");
    root.insertAdjacentHTML(
      "beforeend",
      '<div class="minimal"><div class="loading" role="status">Loading morning data…</div></div>',
    );
    setTriggerValue("request", {
      origin: scope,
      action,
      changes,
      ui: { ...ui },
    });
  }
  function queueTable(rows, full = false) {
    const headers = [
      "Rank",
      "Order",
      "Promised by",
      "Last record",
      ...(full ? ["Reason"] : []),
      "Next check",
      "",
    ];
    return (
      '<div class="order-list">' +
      table(
        headers,
        rows
          .map(
            (o) => `<tr data-open="${o.rank}">
      <td>${String(o.rank).padStart(2, "0")}</td><td>${button("open-" + o.rank, "O" + o.rank, "alias")}</td>
      <td>${promised(o.deadline)}</td><td>${esc(o.milestone)}</td>
      ${full ? '<td class="reason">' + esc(o.reason) + "</td>" : ""}
      <td>${esc(o.action === "Check the missing handoff with the seller." ? "Check seller handoff" : o.action)}</td><td>${iconPair("›", "→")}</td></tr>`,
          )
          .join(""),
      ) +
      "</div>"
    );
  }
  function overview() {
    const { selected: n, eligible: e } = summary;
    if (!e) return empty;
    return `<div class="hero"><div><div class="value">${fmt(n)} <span>/ ${fmt(e)}</span></div>
      <p class="muted">Orders selected from today’s eligible pool</p></div>
      <div><div class="meter" aria-hidden="true"><div style="width:${(100 * n) / e}%"></div></div>
      <div class="split"><span>${fmt(n)} selected</span><span class="muted">${fmt(e - n)} outside the queue</span></div></div></div>
      <div class="split hint"><span>${missing === n ? "All " + fmt(n) : fmt(missing) + " of " + fmt(n)} selected orders lack a handoff record.</span>
      <span class="muted">${fmt(comparison.shared_orders)} orders appear in both strategies.</span></div>
      <div class="split section"><h2>First investigations</h2>${button("queue", "Open queue  →", "")}</div>
      ${queueTable(orders.slice(0, 5))}
      <div class="split section"><h2>Morning briefing</h2>${button("brief", answers.brief ? "Regenerate briefing" : questions.brief)}</div>
      ${evidence(answers.brief?.result) || '<p class="sm">Generate a cited summary on demand with the offline provider.</p>'}`;
  }
  function queue() {
    const matches = orders.filter((o) => !filter || o.milestone === filter);
    const options = [...new Set(orders.map((o) => o.milestone))];
    return `<div class="split hint"><div class="tools"><label>Capacity scenario &nbsp;
      <input id="capacity" type="number" required min="1" max="500" value="${scope.capacity}" style="width:95px"></label>
      ${button("apply", "Apply")}${button("reset", "Reset to 100", "")}</div>
      ${selectBox("filter", "Filter current queue", ["", ...options], filter, (x) => x || "All milestones")}</div>
      <p class="sm">${matches.length} of ${orders.length} selected · Filters keep original ranks. Both rules select ${summary.selected} orders, with ${comparison.shared_orders} shared.</p>
      ${orders.length ? queueTable(matches.slice(offset, offset + 15), true) : empty}
      ${matches.length > 15 ? `<div class="split section">${button("prev", "← Previous", "")}<span>${offset + 1}–${Math.min(offset + 15, matches.length)} of ${matches.length}</span>${button("next", "Next →", "")}</div>` : ""}`;
  }
  function details() {
    const o = selected(),
      d = current("details"),
      model = d?.explanation;
    if (!o) return empty;
    return `${button("queue", "← Return to queue", "back")}
      <div class="grid"><div class="stack"><h2>Rank ${o.rank} · ${esc(o.milestone)}</h2><p>${esc(o.reason)}</p>
      <p>Approved · ${stamp(o.approved_at)}<br>Carrier handoff · ${stamp(o.handoff_at)}<br>Deadline (exclusive) · ${stamp(o.deadline)}</p>
      <p>${o.remaining_hours.toFixed(1)} hours left · ${o.seller_count} linked seller${o.seller_count === 1 ? "" : "s"}</p>
      ${o.seller_id ? button("seller", sellerName(o.seller_id) + " · " + (d?.seller?.observed_deliveries ?? "Unknown") + " observed deliveries →") : ""}
      </div><div class="stack"><h2>Model factors</h2>
      ${
        model?.status === "available"
          ? `<p>Uncalibrated score ${model.score.toFixed(4)} · Contributions in log-odds</p>
      ${model.factors.map((f) => "<p>" + esc(f.feature) + " · " + f.contribution.toFixed(3) + '<br><span class="sm">' + esc(f.description) + "</span></p>").join("")}`
          : '<p class="muted">No model explanation for this snapshot. The queue uses SQL rankings.</p>'
      }
      </div></div><div class="band stack"><h2>Queue suggestion</h2><p>${esc(o.action)}</p><p class="sm">This is not approval to contact anyone. A manual policy review takes priority.</p><div class="actions">${button("policy", "Check demo policy")}${button("copilot", "Investigate in Copilot →", "solid")}</div>
      ${evidence(current("policy"))}</div>`;
  }
  function earlierBox() {
    return data.earlierDates.length
      ? "<label>Compare with &nbsp;" +
          selectBox(
            "earlier",
            "Earlier morning",
            data.earlierDates,
            ui.earlier,
            day,
          ) +
          "</label>"
      : '<span class="sm">No earlier morning available.</span>';
  }
  function sellerPage() {
    if (!sellers.length)
      return orders.length
        ? "<p>No representative seller available.</p>"
        : empty;
    const id = selected()?.seller_id || sellers[0],
      rows = orders.filter((o) => o.seller_id === id);
    const detail = current("details"),
      s = detail?.seller,
      prior = detail?.earlier;
    return `<div class="tools">${selectBox("seller", "Seller", sellers, id, sellerName)} ${earlierBox()}${button("seller", "Load history")}</div>
      <div class="grid band"><div class="stack"><h2>${sellerName(id)}</h2>
      ${
        s
          ? `<div class="number">${rate(s.late_share)}</div><p>Observed late share · ${s.observed_deliveries} deliveries<br>Marketplace · ${rate(s.market_share_late)}</p>
      <p class="sm">Minimum sample ${s.minimum_sample} deliveries. ${s.representative_orders} eligible orders assigned to this seller.</p>`
          : '<p class="muted">Select a seller to load observed performance.</p>'
      }</div>
      <div class="stack"><h2>Earlier snapshot</h2>
      ${
        prior
          ? `<p>${day(prior.cutoff)} · ${prior.observed_deliveries} observed deliveries · ${rate(prior.late_share)}</p>
      <p>${s?.late_share != null && prior.late_share != null ? ((s.late_share - prior.late_share) * 100).toFixed(1) + " percentage points change" : "Too few observations to compare rates."}</p>
      <p class="sm">Cumulative histories overlap. Changes do not establish a cause.</p>`
          : '<p class="muted">No comparable seller history loaded.</p>'
      }</div></div>
      <div class="section split"><h2>${rows.length} selected orders</h2><span class="sm">${rows.filter((o) => o.seller_count > 1).length} with multiple sellers</span></div>${queueTable(rows)}`;
  }
  function copilot() {
    return `<div class="reading stack"><p class="muted">Guided offline investigations · Configuration C · Human review required</p>
      <div class="tools">${
        orders.length
          ? selectBox(
              "rank",
              "Order",
              orders.map((o) => o.rank),
              ui.rank,
              (n) => "Order O" + n,
            )
          : ""
      }${earlierBox()}</div>
      <div class="actions">${["summary", "capacity", ...(orders.length ? ["order", "policy", "trend", "draft"] : [])].map((k) => button(k, questions[k])).join("")}</div>
      <p class="sm">Drafts stay here. Nothing is sent. Changing the morning, rule or capacity clears the conversation.</p>
      ${data.history
        .map(
          (
            h,
          ) => `<div class="band"><div class="split"><h3>${esc(questions[h.kind])}</h3>${["summary", "capacity"].includes(h.kind) ? "" : button("open-" + h.rank, "Open O" + h.rank + " →", "")}</div>
        ${h.kind === "trend" ? '<p class="sm">S1 refers to the representative seller for O' + h.rank + " in this investigation.</p>" : ""}
        ${evidence(h.result)}</div>`,
        )
        .join("")}</div>`;
  }
  function draw(intro = false) {
    cleanup?.();
    cleanup = null;
    root.onclick = root.onchange = root.onsubmit = null;
    if (ui.terminal) {
      root.className = "";
      const aliases = new Map(orders.map((o) => [o.order_id, "O" + o.rank]));
      const terminalData = {
        ...data,
        orders: orders.map((o) => ({
          ...o,
          order_id: "O" + o.rank,
          seller_id: o.seller_id ? sellers.indexOf(o.seller_id) + 1 : null,
        })),
        other: data.other.map((id) => aliases.get(id)).filter(Boolean),
      };
      const originalRank = ui.rank;
      cleanup = dispatch({
        root,
        data: terminalData,
        rank: ui.rank,
        reviewed,
        intro,
        change: (changes) => send(null, changes),
        select: (n) => {
          ui.rank = n;
        },
        exit: () => {
          ui.terminal = false;
          ui.rank = originalRank;
          draw();
          root.scrollIntoView();
        },
      });
      return;
    }
    // An inline briefing refresh should leave the reader at the same position.
    const refreshingBrief =
      ui.page === "Overview" &&
      answers.brief &&
      root.querySelector('[data-do="brief"]');
    if (!refreshingBrief) root.scrollIntoView({ block: "start" });
    root.className = "minimal";
    const page = ui.page;
    const title = {
      Overview: "Morning overview",
      "Risk queue": "Risk queue",
      Order: "Order O" + ui.rank,
      Sellers: "Seller intelligence",
      Copilot: "AI copilot",
      Performance: "Model & AI performance",
    }[page];
    const content = {
      Overview: overview,
      "Risk queue": queue,
      Order: details,
      Sellers: sellerPage,
      Copilot: copilot,
      Performance: () => performance(data.evaluation),
    }[page];
    root.innerHTML = `<header><button class="brand" data-do="Overview">${logo} Fulfilment</button>
      <nav aria-label="Workspace">${data.pages.map((p) => `<button data-do="${p}" ${p === (page === "Order" ? "Risk queue" : page) ? 'aria-current="page"' : ""}>${p}</button>`).join("")}</nav>
      <div class="source">${esc(data.source)} ${data.runs.length > 1 ? selectBox("run", "Run", data.runs, scope.run_id) : ""}</div></header>
      <div class="title split"><h1>${title}</h1>${
        page === "Performance"
          ? ""
          : `<div class="tools">
        ${scope.capacity !== 100 ? button("queue", scope.capacity + " slots · scenario", "") : ""}
        ${selectBox("strategy", "Ranking strategy", ["deadline", "milestone"], scope.strategy, (s) => (s === "deadline" ? "Deadline-first" : "Milestones"))}
        ${selectBox("morning", "Morning", data.dates, scope.cutoff, stamp)}</div>`
      }</div>
      ${content()}`;
    if (refreshingBrief)
      root.querySelector('[data-do="brief"]').focus({ preventScroll: true });
    root.onclick = (e) => {
      const key = e.target.closest("[data-do]")?.dataset.do;
      const rank =
        e.target.closest("[data-open]")?.dataset.open || key?.split("-")[1];
      if (rank) {
        ui.rank = Number(rank);
        ui.page = "Order";
        send("details");
        return;
      }
      if (!key) return;
      if (data.pages.includes(key)) {
        ui.page = key;
        if (key === "Sellers" && sellers.length) {
          loadSeller(selected()?.seller_id || sellers[0]);
          return;
        }
        offset = 0;
        filter = "";
      } else if (key === "seller") {
        loadSeller(selected()?.seller_id || sellers[0]);
        return;
      } else if (key === "queue") ui.page = "Risk queue";
      else if (key === "copilot") ui.page = "Copilot";
      else if (key === "next") {
        if (
          offset + 15 <
          orders.filter((o) => !filter || o.milestone === filter).length
        )
          offset += 15;
      } else if (key === "prev") offset = Math.max(0, offset - 15);
      else if (key === "reset") {
        send(null, { capacity: 100 });
        return;
      } else if (key === "apply") {
        const field = root.querySelector("#capacity");
        if (field.reportValidity() && field.value)
          send(null, { capacity: field.valueAsNumber });
        return;
      } else if (Object.hasOwn(questions, key)) {
        send(key);
        return;
      }
      draw();
    };
    function loadSeller(id) {
      ui.page = "Sellers";
      ui.rank = orders.find((o) => o.seller_id === id).rank;
      send("details");
    }
    root.onchange = ({ target: { id, value } }) => {
      if (id === "strategy") send(null, { strategy: value });
      if (id === "morning") send(null, { cutoff: value });
      if (id === "run") send(null, { run_id: value });
      if (id === "seller") loadSeller(value);
      if (id === "filter") {
        filter = value;
        offset = 0;
        draw();
      }
      if (id === "rank") ui.rank = Number(value);
      if (id === "earlier") {
        ui.earlier = value;
        if (ui.page === "Sellers") send("details");
      }
    };
  }
  const code = "uuddlrlrba";
  function konami(e) {
    if (ui.terminal || busy) return;
    const el = e.composedPath()[0];
    if (
      e.ctrlKey ||
      e.metaKey ||
      e.altKey ||
      e.isComposing ||
      el.isContentEditable ||
      el.matches?.("input,textarea,select")
    ) {
      pattern = "";
      return;
    }
    if (e.repeat) return;
    const token = {
      ArrowUp: "u",
      ArrowDown: "d",
      ArrowLeft: "l",
      ArrowRight: "r",
      b: "b",
      a: "a",
    }[e.key.length === 1 ? e.key.toLowerCase() : e.key];
    pattern = token ? pattern + token : "";
    while (pattern && !code.startsWith(pattern)) pattern = pattern.slice(1);
    if (pattern.length >= 2 && token && e.key.startsWith("Arrow"))
      e.preventDefault();
    if (pattern === code) {
      e.preventDefault();
      e.stopImmediatePropagation();
      pattern = "";
      ui.terminal = true;
      draw(true);
      root.scrollIntoView({ block: "start" });
    }
  }
  draw();
  document.addEventListener("keydown", konami, true);
  function dispose() {
    if (document[owner] !== dispose) return;
    document.removeEventListener("keydown", konami, true);
    cleanup?.();
    delete document[owner];
  }
  document[owner] = dispose;
  return dispose;
}
