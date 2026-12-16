// Opt-in, short local tones. No audio files or persisted preferences.
let enabled = false;
let audio: AudioContext | undefined;

export function chime(direction: "in" | "out" | "review") {
  if (!enabled || !audio || audio.state !== "running") return;
  const notes =
    direction === "in"
      ? [330, 495, 660]
      : direction === "out"
        ? [495, 330]
        : [740];
  const ctx = audio;
  notes.forEach((frequency, i) => {
    const start = ctx.currentTime + i * 0.075;
    const oscillator = ctx.createOscillator();
    const gain = ctx.createGain();
    oscillator.type = "triangle";
    oscillator.frequency.value = frequency;
    gain.gain.setValueAtTime(0, start);
    gain.gain.linearRampToValueAtTime(0.05, start + 0.008);
    gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.15);
    oscillator.connect(gain).connect(ctx.destination);
    oscillator.start(start);
    oscillator.stop(start + 0.16);
  });
}

export function wireSound(root: HTMLElement) {
  if (!window.AudioContext) return;
  const button = document.createElement("button");
  button.dataset.part = "sound";
  const replay = root.querySelector<HTMLButtonElement>("[data-part=replay]")!;
  replay.before(button);
  function update() {
    button.textContent = enabled ? "SOUND ON" : "SOUND OFF";
    button.setAttribute("aria-pressed", String(enabled));
  }
  update();
  button.onclick = async () => {
    if (enabled) {
      enabled = false;
      void audio?.close();
      audio = undefined;
      update();
      return;
    }
    try {
      audio ??= new AudioContext();
      await audio.resume();
      if (!button.isConnected || audio?.state !== "running") return;
      enabled = true;
      update();
      chime("in");
    } catch {
      button.textContent = "SOUND UNAVAILABLE";
      button.disabled = true;
    }
  };
  replay.addEventListener("click", () => chime("in"));
  const rows = root.querySelector("[data-part=rows]")!;
  const observer = new MutationObserver((records) => {
    if (
      records.some(
        (r) =>
          r.oldValue?.includes("reviewed") !==
          (r.target as HTMLElement).classList.contains("reviewed"),
      )
    )
      chime("review");
  });
  observer.observe(rows, {
    subtree: true,
    attributes: true,
    attributeFilter: ["class"],
    attributeOldValue: true,
  });
  return () => observer.disconnect();
}
