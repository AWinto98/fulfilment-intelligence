import { createContext, useContext } from "react";
import type { operations } from "./api";

type Operation = operations["workspace"];
export type RequestBody =
  Operation["requestBody"]["content"]["application/json"];
export type Data = Operation["responses"][200]["content"]["application/json"];
export type Mode = RequestBody["mode"];
export type Action = NonNullable<RequestBody["action"]>;
export type Order = Data["orders"][number];
export type EvidenceResult = Extract<Data["result"], { status: string }>;
export type Details = Extract<Data["result"], { seller: unknown }>;
export type Entry = {
  kind: Exclude<Action, "details" | "brief">;
  rank: number;
  result: EvidenceResult;
};
export const pages = [
  "Overview",
  "Risk queue",
  "Sellers",
  "Copilot",
  "Performance",
] as const;
export type Page = (typeof pages)[number] | "Order";
export const Context = createContext<{
  data: Data;
  rank: number;
  earlier: string | null;
  page: Page;
  history: Entry[];
  details: Details | null;
  brief: EvidenceResult | null;
  policy: EvidenceResult | null;
  setRank: (rank: number) => void;
  setEarlier: (earlier: string) => void;
  busy: boolean;
  sellerName: (id: string | null) => string;
  open: (rank: number) => void;
  go: (page: Page) => void;
  change: (changes: Partial<Data["scope"]>) => void;
  ask: (action: Action) => void;
} | null>(null);

export function useWorkspace() {
  const ctx = useContext(Context);
  if (!ctx) throw Error("Missing workspace");
  return ctx;
}
const dateFormat = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});
export const day = (iso: string) =>
  dateFormat.format(new Date(iso.slice(0, 10) + "T00:00:00Z"));
export const stamp = (iso?: string | null) =>
  iso ? day(iso) + " · " + iso.slice(11, 16) : "No record";
export const promised = (iso: string) =>
  dateFormat.format(new Date(Date.parse(iso + "Z") - 1));
export function Icon({ from, to }: { from: string; to: string }) {
  return (
    <span className="icon-pair" aria-hidden="true">
      <i>{from}</i>
      <i>{to}</i>
    </span>
  );
}

export function Evidence({ result }: { result: EvidenceResult | null }) {
  if (!result) return null;
  return (
    <article className="status stack">
      {result.status !== "ok" && (
        <strong>Incomplete evidence · review limitations</strong>
      )}
      {result.draft && (
        <>
          <strong>Internal draft · nothing sent</strong>
          <p>
            Based on queue routing only. Check the applicable policy before any
            contact. A manual review decision takes priority over this draft.
          </p>
        </>
      )}
      {result.findings.map((finding, index) => (
        <div className="fact" key={`${finding.id}-${index}`}>
          {finding.text}
          <br />
          <code>{finding.id}</code>
        </div>
      ))}
      <details open={result.status !== "ok" ? true : undefined}>
        <summary>
          <Icon from="›" to="⌄" /> Evidence and limitations
        </summary>
        <p>{result.calls.join(" · ") || "Morning snapshot"}</p>
        {result.limitations.map((text, index) => (
          <p className="sm" key={index}>
            {text}
          </p>
        ))}
      </details>
    </article>
  );
}
