import { wireSound } from "./signal";
import { useEffect, useRef } from "react";
import mount from "../../app/dispatch.js";
import { promised, useWorkspace } from "./shared";

// Only the fixed glyph pairs used by DISPATCH are emitted as markup.
const icons = (from: string) =>
  '<span class="icon-pair" aria-hidden="true">' +
  (from === "→" ? "<i>→</i>" : "<i>↵</i>") +
  "<i>✓</i></span>";

export function Terminal({
  exit,
  reviewed,
}: {
  exit: () => void;
  reviewed: Set<string>;
}) {
  const { data, rank, change, sellerName } = useWorkspace();
  const root = useRef<HTMLDivElement>(null);
  const intro = useRef(true);
  useEffect(() => {
    const aliases = new Map(data.orders.map((o) => [o.order_id, "O" + o.rank]));
    const orders = data.orders.map((o) => ({
      ...o,
      order_id: aliases.get(o.order_id),
      seller_id: o.seller_id ? sellerName(o.seller_id).slice(7) : null,
    }));
    const other = data.other.map((id) => aliases.get(id)).filter(Boolean);
    const dispose = mount(
      {
        root: root.current!,
        data: { ...data, orders, other },
        rank,
        reviewed,
        intro: intro.current,
        change,
        exit,
      },
      promised,
      icons,
    );
    intro.current = false;
    const node = root.current!;
    const removeSound = wireSound(node);
    const boot = node.querySelector<HTMLElement>("[data-part=boot]")!;
    const log = document.createElement("div");
    log.className = "boot-log";
    for (const line of [
      "> LOCAL LINK   /   " + data.source.toUpperCase(),
      "> " +
        data.scope.cutoff.slice(0, 10) +
        "   /   " +
        orders.length +
        " ORDERS",
      "> QUEUE READY _",
    ]) {
      const item = document.createElement("div");
      item.textContent = line;
      log.append(item);
    }
    boot.querySelector(".load")!.before(log);
    const observer = new MutationObserver(() =>
      node.classList.toggle("rebuilding", boot.hidden),
    );
    observer.observe(boot, { attributes: true, attributeFilter: ["hidden"] });
    return () => {
      observer.disconnect();
      node.classList.remove("rebuilding");
      removeSound?.();
      dispose();
    };
  }, [data, rank, reviewed, change, exit, sellerName]);
  return <div ref={root} />;
}
export function useKonami(enabled: boolean, activate: () => void) {
  useEffect(() => {
    if (!enabled) return;
    let pattern = "";
    const code = "uuddlrlrba";
    const keys: Record<string, string> = {
      ArrowUp: "u",
      ArrowDown: "d",
      ArrowLeft: "l",
      ArrowRight: "r",
      b: "b",
      a: "a",
    };
    function onKey(e: KeyboardEvent) {
      const el = e.target;
      if (
        e.ctrlKey ||
        e.altKey ||
        e.metaKey ||
        e.isComposing ||
        (el instanceof HTMLElement &&
          (el.isContentEditable ||
            el.matches("input,textarea,select") ||
            el.closest(".calendar")))
      ) {
        pattern = "";
        return;
      }
      if (e.repeat) return;
      const token = keys[e.key.length === 1 ? e.key.toLowerCase() : e.key];
      pattern = token ? pattern + token : "";
      while (pattern && !code.startsWith(pattern)) pattern = pattern.slice(1);
      if (pattern.length >= 2 && e.key.startsWith("Arrow")) e.preventDefault();
      if (pattern === code) {
        e.preventDefault();
        activate();
      }
    }
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [enabled, activate]);
}
