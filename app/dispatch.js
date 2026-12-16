function dispatch(ctx) {
  const { root, data, exit, change } = ctx;
  const queue = Array.isArray(data.orders) ? data.orders : [];
  const reviewed = ctx.reviewed || new Set();
  const $ = (part) => root.querySelector(`[data-part="${part}"]`);
  root.classList.add("terminal");
  root.innerHTML = `<div class=shell>
<header><div class=flex><i class=dot></i> FULFILMENT <span class=dim>/ OPERATIONS</span></div><div class=flex><span class=dim>SYNTHETIC DEMO</span><button data-part=motion>CRT ON</button><button data-part=replay>▶ REPLAY INTRO</button></div></header>
<div class=hero><div><div data-part=title></div><div class=dim>MORNING OVERVIEW &nbsp; / &nbsp; LOCAL TERMINAL 06</div></div>
<svg class=truck viewBox="0 0 160 46" fill="currentColor" shape-rendering="crispEdges" aria-label="Delivery van" role=img>
<g class=speed><path d="M20 8h42v2H20zM5 15h46v2H5zM34 22h25v2H34zM12 29h48v2H12zM25 35h18v2H25zM55 15h5v2h-5zM16 22h14v2H16z"/></g>
<path d="M67 3h48v27H67zM117 10h17v4h4v4h4v5h6v4h3v9H65v-4h52z"/><path fill="#090a08" d="M121 14h10v4h4v4h-14zM121 25h5v2h-5zM75 12h17V8h5v4h4v4h4v3h-4v4h-4v3h-5v-5H75v-3h18v-3H75z"/>
<g data-part=wheel><path d="M77 29h10v3h3v8h-3v3H77v-3h-3v-8h3z" fill="#090a08"/><path d="M79 31h6v3h3v4h-3v3h-6v-3h-3v-4h3z"/><path fill="#090a08" d="M80 34h4v4h-4z"/></g><path d="M128 29h10v3h3v8h-3v3h-10v-3h-3v-8h3z" fill="#090a08"/><path d="M130 31h6v3h3v4h-3v3h-6v-3h-3v-4h3z"/><path class=road d="M0 45h160" stroke="currentColor" stroke-dasharray="7 3"/></svg>
<div class=date><strong></strong><span class=yellow></span> <span class=dim>/ CUTOFF</span></div></div>
<div class=layout>
<section><div class=bar><div><em>01</em> ORDER MAP</div><span data-part=hint></span></div><div class=content><div class=map data-part=map></div><div class=legend><span><i class=lit></i><b data-part=shared></b> in both</span><span><i class=other></i><b data-part=only></b> this queue only</span><span><i></i><b data-part=outside></b> outside queue</span></div></div></section>
<section><div class=bar><div><em>02</em> CAPACITY</div><span>SCENARIO</span></div><div class=content><div class=stat><div class=flex><div data-part=count></div><span class=num></span></div><div class=controls><button data-part=minus aria-label="Remove ten slots">−</button><b>10</b><button data-part=plus aria-label="Add ten slots">+</button></div></div><div class=options><button data-part=deadline>Deadline-first</button><button data-part=milestone>Milestones</button></div><div class=note data-part=note></div></div></section>
<section><div class=bar><div><em>03</em> RISK QUEUE</div><div class=pager><span data-part=range></span><button data-part=prev aria-label="Previous page">←</button><button data-part=next aria-label="Next page">→</button></div></div><div class=list><div class="row labels"><span>RANK</span><span>ORDER</span><span>PROMISE</span><span>LEFT</span><span>RECORD</span><span></span></div><div data-part=rows></div></div></section>
<section><div class=bar><div><em>04</em> ORDER DETAIL</div><span data-part=pos></span></div><div class=inside data-part=details aria-live=polite></div></section>
</div>
<footer><div><kbd>↑ ↓</kbd> Select</div><div><kbd>Enter</kbd> Mark reviewed</div><div><kbd>S</kbd> Switch rule</div><div><kbd>R</kbd> Reset</div><span class="dim hide">Right-click a row for options</span><button data-part=exit>Back to Minimal ↗</button></footer>
</div>
<div class=menu data-part=menu hidden><button data-part=mark>Mark reviewed</button><button data-part=jump>Jump to top</button><button data-part=closeMenu>Close menu</button></div>
<div class=boot data-part=boot hidden><div class=between><span>▶ PLAY &nbsp; SP</span><span>00:00:01</span></div><div data-part=bootlogo></div><div class=load></div><div class=between><span>LOADING MORNING QUEUE</span><span>CLICK TO SKIP</span></div></div>
`;
  const font = {
    D: [30, 27, 27, 27, 27, 27, 30],
    I: [31, 14, 14, 14, 14, 14, 31],
    S: [15, 24, 24, 14, 3, 3, 30],
    P: [30, 27, 27, 30, 24, 24, 24],
    A: [14, 27, 27, 31, 27, 27, 27],
    T: [31, 31, 14, 14, 14, 14, 14],
    C: [15, 24, 24, 24, 24, 24, 15],
    H: [27, 27, 27, 31, 27, 27, 27],
    0: [14, 27, 27, 27, 27, 27, 14],
    1: [6, 14, 6, 6, 6, 6, 15],
    2: [30, 3, 3, 14, 24, 24, 31],
    3: [30, 3, 3, 14, 3, 3, 30],
    4: [27, 27, 27, 31, 3, 3, 3],
    5: [31, 24, 24, 30, 3, 3, 30],
    6: [15, 24, 24, 30, 27, 27, 14],
    7: [31, 3, 6, 6, 12, 12, 12],
    8: [14, 27, 27, 14, 27, 27, 14],
    9: [14, 27, 27, 15, 3, 3, 30],
  };
  function pixels(s) {
    let path = "";
    Array.from(s).forEach((ch, i) =>
      font[ch].forEach((bits, y) => {
        for (let x = 0; x < 5; x++)
          if (bits & (16 >> x))
            path += "M" + (i * 6 + x) + " " + y + "h1v1h-1Z";
      }),
    );
    return (
      '<svg class="logo" role="img" aria-label="' +
      s +
      '" viewBox="0 0 ' +
      (s.length * 6 - 1) +
      ' 7" shape-rendering="crispEdges"><path fill="currentColor" d="' +
      path +
      '"/></svg>'
    );
  }

  const esc = (s) =>
    String(s ?? "Unavailable").replace(
      /[&<>"']/g,
      (c) =>
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&#39;",
        })[c],
    );
  const pad = (n) => String(n).padStart(3, "0");
  const stamp = (s) =>
    s ? String(s).replace("T", " · ").slice(0, 22) : "No record";
  const scope = data.scope || {},
    eligible = Number(data.summary?.eligible ?? queue.length),
    cap = Number(scope.capacity ?? 100);
  let focus = Math.min(
      queue.length - 1,
      Math.max(0, Number(ctx.rank || 1) - 1),
    ),
    timer,
    disposed = false;
  const others = new Set(data.other || []),
    cells = [];
  $("title").innerHTML = $("bootlogo").innerHTML = pixels("DISPATCH");
  root.querySelector("header .flex:last-child").append($("exit"));
  const source = root.querySelector("header .flex:last-child .dim");
  if (source)
    source.textContent = String(
      data.source || "Source unavailable",
    ).toUpperCase();
  root.querySelector(".date strong").textContent = String(
    scope.cutoff || "Cutoff unavailable",
  ).slice(0, 10);
  root.querySelector(".date .yellow").textContent = String(
    scope.cutoff || "",
  ).slice(11, 19);
  $("count").innerHTML = pixels(String(cap));
  root.querySelector(".stat .num").textContent = "/ " + eligible + " eligible";
  $("minus").disabled = cap <= 1;
  $("plus").disabled = cap >= 500;
  $("minus").onclick = () => change({ capacity: Math.max(1, cap - 10) });
  $("plus").onclick = () => change({ capacity: Math.min(500, cap + 10) });
  for (const strategy of ["deadline", "milestone"]) {
    $(strategy).classList.toggle("active", scope.strategy === strategy);
    $(strategy).setAttribute(
      "aria-pressed",
      String(scope.strategy === strategy),
    );
    $(strategy).onclick = () => change({ strategy });
  }
  const shared =
    data.comparison?.shared_orders ??
    queue.filter((o) => others.has(o.order_id)).length;
  $("shared").textContent = shared;
  $("only").textContent = queue.length - shared;
  $("outside").textContent = Math.max(0, eligible - queue.length);
  $("note").textContent =
    queue.length +
    " selected · " +
    queue.filter((o) => !o.handoff_at).length +
    " without a recorded handoff · Capacity scenario";
  const hint = eligible + " ELIGIBLE";
  $("hint").textContent = hint;
  queue.forEach((o, i) => {
    const b = document.createElement("button");
    b.className = others.has(o.order_id) ? "lit" : "other";
    b.tabIndex = -1;
    b.setAttribute("aria-label", o.order_id + " / RANK " + pad(i + 1));
    b.onmouseenter = () => {
      $("hint").textContent = o.order_id + " / RANK " + pad(i + 1);
    };
    b.onmouseleave = () => {
      $("hint").textContent = hint;
    };
    b.onclick = () => select(i);
    $("map").append(b);
    cells.push(b);
  });
  const placeholders = Math.min(
    Math.max(0, eligible - queue.length),
    Math.max(0, 600 - queue.length),
  );
  for (let i = 0; i < placeholders; i++) {
    const b = document.createElement("span");
    b.className = "map-placeholder";
    b.setAttribute("aria-hidden", "true");
    $("map").append(b);
  }
  if (eligible > queue.length + placeholders) {
    const n = document.createElement("div");
    n.className = "map-note";
    n.textContent =
      "Map shows " +
      queue.length +
      " selected orders and " +
      placeholders +
      " anonymous outside-queue cells. Aggregate counts above cover all " +
      eligible +
      " eligible orders.";
    $("map").after(n);
  }
  function target(i) {
    cells.forEach((c, j) => c.classList.toggle("target", i === j));
  }
  function select(i, refocus = false, notify = true) {
    if (disposed) return;
    if (!queue.length) {
      $("rows").innerHTML =
        '<div class="empty">No orders selected for this morning.</div>';
      $("details").innerHTML =
        '<div class="empty">Choose another morning or capacity scenario.</div>';
      $("range").textContent = "0 / 0";
      $("pos").textContent = "";
      $("prev").disabled = $("next").disabled = true;
      return;
    }
    focus = Math.min(queue.length - 1, Math.max(0, i));
    const start = Math.floor(focus / 8) * 8;
    $("prev").disabled = start === 0;
    $("next").disabled = start + 8 >= queue.length;
    $("range").textContent =
      start +
      1 +
      "–" +
      Math.min(start + 8, queue.length) +
      " / " +
      queue.length;
    // Keep row elements mounted while selecting or reviewing on the same page.
    const rows = $("rows");
    if (rows.dataset.start !== String(start)) {
      rows.replaceChildren();
      rows.dataset.start = start;
    }
    queue.slice(start, start + 8).forEach((o, k) => {
      const j = start + k,
        b = rows.children[k] || document.createElement("button");
      b.className = "row" + (j === focus ? " selected" : "");
      b.setAttribute("aria-pressed", String(j === focus));
      updateRow(b, o);
      if (b.parentNode) return;
      b.innerHTML = [
        pad(j + 1),
        o.order_id,
        promised(o.deadline),
        Number.isFinite(o.remaining_hours)
          ? Math.round(o.remaining_hours) + "h"
          : "—",
        o.milestone,
      ]
        .map((t) => "<span>" + esc(t) + "</span>")
        .join("") + iconPair("→", "✓");
      b.onclick = () => select(j);
      b.oncontextmenu = (e) => {
        e.preventDefault();
        select(j);
        openMenu(e.clientX, e.clientY);
      };
      b.onmouseenter = () => target(j);
      b.onmouseleave = () => target(focus);
      $("rows").append(b);
    });
    const o = queue[focus];
    $("pos").textContent = "RANK " + pad(focus + 1);
    $("details").innerHTML =
      '<div class="between"><span class="order">' +
      esc(o.order_id) +
      '</span><span class="dim small">SELLER ' +
      esc(o.seller_id || "Ambiguous / unavailable") +
      " / " +
      esc(
        Number.isFinite(o.age_hours)
          ? Math.round(o.age_hours) + "H OLD"
          : "AGE UNAVAILABLE",
      ) +
      '</span></div><div class="timeline"><div class="step">Approved<span>' +
      esc(stamp(o.approved_at)) +
      '</span></div><div class="step">Carrier handoff<span>' +
      esc(stamp(o.handoff_at)) +
      '</span></div><div class="step">Deadline (exclusive)<span>' +
      esc(stamp(o.deadline)) +
      '</span></div></div><div class="small yellow">WHY THIS ORDER</div><p>' +
      esc(o.reason) +
      '</p><div class="small yellow">NEXT CHECK</div><p>' +
      esc(o.action) +
      '</p><button class="action" data-part="review">' +
      '<span></span>' + iconPair("↵", "✓") + "</button>";
    updateReview(o);
    $("review").onclick = () => toggle(true);
    target(focus);
    if (refocus)
      $("rows").children[focus - start]?.focus({ preventScroll: true });
    if (notify) ctx.select?.(focus + 1);
  }
  function updateRow(row, order) {
    const done = reviewed.has(order.order_id);
    row.classList.toggle("reviewed", done);
    row.setAttribute("aria-label", [
      order.order_id, promised(order.deadline), order.milestone,
      done ? "Reviewed" : "Unreviewed",
    ].join(", "));
  }
  function updateReview(order) {
    const done = reviewed.has(order.order_id);
    $("review").classList.toggle("reviewed", done);
    $("review").firstElementChild.textContent = done ? "Reviewed · Undo" : "Mark reviewed";
  }
  function toggle(keep = false) {
    const o = queue[focus];
    if (!o) return;
    reviewed.has(o.order_id)
      ? reviewed.delete(o.order_id)
      : reviewed.add(o.order_id);
    updateRow($("rows").querySelector(".selected"), o);
    updateReview(o);
    if (keep) $("review")?.focus({ preventScroll: true });
  }
  function openMenu(x, y) {
    const m = $("menu");
    m.hidden = false;
    $("mark").textContent = reviewed.has(queue[focus]?.order_id)
      ? "Undo review"
      : "Mark reviewed";
    m.style.left =
      Math.max(8, Math.min(x, window.innerWidth - m.offsetWidth - 8)) + "px";
    m.style.top =
      Math.max(8, Math.min(y, window.innerHeight - m.offsetHeight - 8)) + "px";
    $("mark").focus({ preventScroll: true });
  }
  function closeMenu() {
    $("menu").hidden = true;
  }
  $("mark").onclick = () => {
    toggle();
    closeMenu();
  };
  $("jump").onclick = () => {
    select(0, true);
    closeMenu();
  };
  $("closeMenu").onclick = closeMenu;
  $("prev").onclick = () => select((Math.floor(focus / 8) - 1) * 8);
  $("next").onclick = () => select((Math.floor(focus / 8) + 1) * 8);
  function skip() {
    clearTimeout(timer);
    $("boot").hidden = true;
    root.querySelector(".shell").inert = false;
  }
  function play() {
    skip();
    $("boot").hidden = false;
    root.querySelector(".shell").inert = true;
    timer = setTimeout(skip, 1650);
  }
  $("boot").onclick = skip;
  $("replay").onclick = play;
  $("exit").onclick = exit;
  function motion(off) {
    root.classList.toggle("still", off);
    $("motion").textContent = "CRT " + (off ? "OFF" : "ON");
  }
  $("motion").onclick = () => motion(!root.classList.contains("still"));
  function key(e) {
    if (
      root.inert ||
      e.ctrlKey ||
      e.altKey ||
      e.metaKey ||
      /^(INPUT|TEXTAREA|SELECT)$/.test(e.composedPath()[0].tagName)
    )
      return;
    if (e.key === "Escape") {
      e.preventDefault();
      exit();
      return;
    }
    if (!$("boot").hidden) {
      e.preventDefault();
      skip();
      return;
    }
    if (!$("menu").hidden) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      select(focus + (e.key === "ArrowDown" ? 1 : -1), true);
    }
    if (
      e.key === "Enter" &&
      (e.target === document.body ||
        e.composedPath()[0].closest?.('[data-part="rows"]'))
    ) {
      e.preventDefault();
      toggle();
    }
    if (e.key.toLowerCase() === "s") {
      e.preventDefault();
      change({
        strategy: scope.strategy === "deadline" ? "milestone" : "deadline",
      });
    }
    if (e.key.toLowerCase() === "r") {
      e.preventDefault();
      reviewed.clear();
      if (cap === 100 && scope.strategy === "deadline") select(0);
      else change({ strategy: "deadline", capacity: 100 });
    }
  }
  function outside(e) {
    if (!e.composedPath()[0].closest?.(".menu")) closeMenu();
  }
  document.addEventListener("keydown", key);
  document.addEventListener("click", outside);
  select(focus, false, false);
  const quiet = window.matchMedia("(prefers-reduced-motion:reduce)").matches;
  motion(quiet);
  if (ctx.intro && !quiet) play();
  return () => {
    disposed = true;
    clearTimeout(timer);
    document.removeEventListener("keydown", key);
    document.removeEventListener("click", outside);
    root.classList.remove("terminal", "still");
    root.replaceChildren();
  };
}
