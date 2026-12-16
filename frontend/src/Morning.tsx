import { useLayoutEffect, useRef, useState } from "react";
import { day, stamp, Icon } from "./shared";
import "./morning.css";

const monthName = new Intl.DateTimeFormat("en-GB", {
  month: "long",
  timeZone: "UTC",
});
const monthLabel = (month: string) =>
  monthName.format(new Date(month + "-01T00:00:00Z"));
type Props = {
  id: "morning" | "earlier";
  dates: string[];
  value: string;
  onChange: (date: string) => void;
  disabled?: boolean;
};

export function Morning({ id, dates, value, onChange, disabled }: Props) {
  const index = dates.indexOf(value);
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const label = id === "morning" ? "Morning" : "Earlier morning";
  const text = id === "morning" ? stamp(value) : day(value);
  function close() {
    setOpen(false);
    trigger.current?.focus({ preventScroll: true });
  }
  return (
    <div
      className="date-control"
      role="group"
      aria-label={label}
      onBlur={(e) => {
        if (e.relatedTarget && !e.currentTarget.contains(e.relatedTarget))
          setOpen(false);
      }}
    >
      {id === "morning" && (
        <button
          className="step-date"
          aria-label="Previous morning"
          disabled={index <= 0}
          onClick={() => {
            setOpen(false);
            onChange(dates[index - 1]);
          }}
        >
          <Icon from="‹" to="←" />
        </button>
      )}
      <button
        ref={trigger}
        id={id}
        className="date-trigger"
        aria-label={label + ", " + text}
        disabled={disabled}
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen(!open)}
      >
        {text}
        <svg
          width="15"
          height="15"
          aria-hidden="true"
          viewBox="0 0 20 20"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.4"
        >
          <rect x="2" y="4" width="16" height="14" rx="2" />
          <path d="M2 8h16M6 2v4m8-4v4" />
        </svg>
      </button>
      {id === "morning" && (
        <button
          className="step-date"
          aria-label="Next morning"
          disabled={index >= dates.length - 1}
          onClick={() => {
            setOpen(false);
            onChange(dates[index + 1]);
          }}
        >
          <Icon from="›" to="→" />
        </button>
      )}
      {open && (
        <Calendar
          key={value}
          dates={dates}
          value={value}
          label={label}
          close={close}
          choose={(date) => {
            close();
            if (date !== value) onChange(date);
          }}
        />
      )}
    </div>
  );
}

function Calendar({
  dates,
  value,
  label,
  close,
  choose,
}: Pick<Props, "dates" | "value"> & {
  label: string;
  close: () => void;
  choose: (date: string) => void;
}) {
  const panel = useRef<HTMLDivElement>(null);
  const [cursor, setCursor] = useState(value);
  const [monthsView, setMonthsView] = useState(false);
  const months = [...new Set(dates.map((d) => d.slice(0, 7)))];
  const month = cursor.slice(0, 7);
  const offset = months.indexOf(month);
  const first = new Date(month + "-01T00:00:00Z");
  const days = new Date(
    Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0),
  ).getUTCDate();
  const available = new Map(dates.map((date) => [date.slice(0, 10), date]));
  function moveMonth(next: string) {
    if (!next) return;
    setCursor(
      available.get(next + cursor.slice(7, 10)) ??
        dates.find((d) => d.startsWith(next))!,
    );
    setMonthsView(false);
  }
  useLayoutEffect(() => {
    const box = panel.current!;
    const anchor = box.parentElement!;
    function position() {
      const rect = anchor.getBoundingClientRect();
      const left = Math.min(
        innerWidth - box.offsetWidth - 16,
        Math.max(12, rect.right - box.offsetWidth),
      );
      const below = rect.bottom + 6;
      const above = rect.top - box.offsetHeight - 6;
      box.style.left = left + "px";
      box.style.top =
        Math.max(
          10,
          below + box.offsetHeight <= innerHeight - 10
            ? below
            : above >= 10
              ? above
              : innerHeight - box.offsetHeight - 10,
        ) + "px";
    }
    function outside(e: PointerEvent) {
      if (!anchor.contains(e.target as Node)) close();
    }
    position();
    box
      .querySelector<HTMLButtonElement>("[data-cursor=true]")
      ?.focus({ preventScroll: true });
    window.addEventListener("resize", position);
    window.addEventListener("scroll", position, true);
    document.addEventListener("pointerdown", outside);
    return () => {
      window.removeEventListener("resize", position);
      window.removeEventListener("scroll", position, true);
      document.removeEventListener("pointerdown", outside);
    };
  }, [cursor, monthsView]);
  return (
    <div
      ref={panel}
      className="calendar"
      role="dialog"
      aria-label={"Choose " + label.toLowerCase()}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.preventDefault();
          if (monthsView) setMonthsView(false);
          else close();
          return;
        }
        if (monthsView) return;
        const delta: Record<string, number> = {
          ArrowLeft: -1,
          ArrowRight: 1,
          ArrowUp: -7,
          ArrowDown: 7,
        };
        if (e.key === "PageUp" || e.key === "PageDown") {
          e.preventDefault();
          moveMonth(months[offset + (e.key === "PageUp" ? -1 : 1)]);
        }
        if (delta[e.key]) {
          e.preventDefault();
          const next = dates[dates.indexOf(cursor) + delta[e.key]];
          if (next) setCursor(next);
        }
      }}
    >
      {monthsView ? (
        <>
          {[...new Set(months.map((m) => m.slice(0, 4)))].map((year) => (
            <div key={year}>
              <div className="year">{year}</div>
              <div className="months">
                {months
                  .filter((m) => m.startsWith(year))
                  .map((m) => (
                    <button
                      key={m}
                      data-cursor={m === month}
                      aria-label={monthLabel(m) + " " + year}
                      onClick={() => moveMonth(m)}
                    >
                      {monthLabel(m).slice(0, 3)}
                    </button>
                  ))}
              </div>
            </div>
          ))}
        </>
      ) : (
        <>
          <div className="calendar-head">
            <button
              aria-label="Previous month"
              disabled={!offset}
              onClick={() => moveMonth(months[offset - 1])}
            >
              <Icon from="‹" to="←" />
            </button>
            <button
              aria-label="Choose month and year"
              onClick={() => setMonthsView(true)}
            >
              {monthLabel(month)} {month.slice(0, 4)} <Icon from="⌄" to="↓" />
            </button>
            <button
              aria-label="Next month"
              disabled={offset === months.length - 1}
              onClick={() => moveMonth(months[offset + 1])}
            >
              <Icon from="›" to="→" />
            </button>
          </div>
          <div className="days">
            {["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"].map((w) => (
              <span key={w} aria-hidden="true">
                {w}
              </span>
            ))}
            {Array.from({ length: days }, (_, i) => {
              const iso = month + "-" + String(i + 1).padStart(2, "0");
              const date = available.get(iso);
              return (
                <button
                  key={iso}
                  style={
                    i === 0
                      ? { gridColumnStart: ((first.getUTCDay() + 6) % 7) + 1 }
                      : undefined
                  }
                  disabled={!date}
                  aria-label={day(iso)}
                  aria-pressed={date === value}
                  tabIndex={date === cursor ? 0 : -1}
                  data-cursor={date === cursor}
                  onClick={() => date && choose(date)}
                >
                  {i + 1}
                </button>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}
