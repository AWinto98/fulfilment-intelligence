declare module "*dispatch.js" {
  export default function mount(
    context: {
      root: HTMLDivElement;
      data: object;
      rank: number;
      reviewed: Set<string>;
      intro: boolean;
      change: (scope: Partial<import("./shared").Data["scope"]>) => void;
      exit: () => void;
    },
    promised: (iso: string) => string,
    iconPair: (from: string, to: string) => string,
  ): () => void;
}
