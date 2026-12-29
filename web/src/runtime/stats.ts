/** Times between animation frames over the last few seconds. */
export class FrameStats {
  #times: number[] = [];

  add(ms: number) {
    this.#times.push(ms);
    if (this.#times.length > 300) this.#times.shift();
  }

  summary() {
    const sorted = [...this.#times].sort((a, b) => a - b);
    const at = (q: number) => sorted[Math.floor(q * (sorted.length - 1))] ?? 0;
    return { median: at(0.5), p95: at(0.95) };
  }
}
