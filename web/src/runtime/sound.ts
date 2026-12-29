/** Small synthesized sounds. Chrome must allow audio without a click; see README.md. */

export interface ToneOptions {
  /** Glide to this frequency in Hz. */
  to?: number;
  type?: OscillatorType;
  /** 0 to 1. */
  volume?: number;
  /** Seconds before it starts. */
  delay?: number;
}

export class Sound {
  #context: AudioContext | null = null;

  constructor() {
    const resume = () => void this.#context?.resume();
    addEventListener('keydown', resume);
    addEventListener('pointerdown', resume);
  }

  /** Play one note. */
  tone(hz: number, seconds: number, { to = hz, type = 'sine', volume = 0.3, delay = 0 }: ToneOptions = {}) {
    const context = this.#ready();
    if (!context) return;
    const start = context.currentTime + delay;
    const oscillator = new OscillatorNode(context, { type, frequency: hz });
    oscillator.frequency.setValueAtTime(hz, start);
    oscillator.frequency.exponentialRampToValueAtTime(to, start + seconds);
    this.#play(context, oscillator, start, seconds, volume);
  }

  /** Play a burst of filtered noise: knocks, whooshes, crashes. */
  noise(seconds: number, { hz = 1000, volume = 0.3, delay = 0 } = {}) {
    const context = this.#ready();
    if (!context) return;
    const buffer = context.createBuffer(1, Math.ceil(context.sampleRate * seconds), context.sampleRate);
    const samples = buffer.getChannelData(0);
    for (let i = 0; i < samples.length; i++) samples[i] = Math.random() * 2 - 1;
    const source = new AudioBufferSourceNode(context, { buffer });
    const filter = new BiquadFilterNode(context, { type: 'bandpass', frequency: hz, Q: 0.8 });
    source.connect(filter);
    this.#play(context, source, context.currentTime + delay, seconds, volume, filter);
  }

  #ready() {
    this.#context ??= new AudioContext({ latencyHint: 'interactive' });
    // While audio is blocked, drop sounds instead of queueing them all up.
    if (this.#context.state === 'running') return this.#context;
    void this.#context.resume();
    return null;
  }

  #play(context: AudioContext, source: AudioScheduledSourceNode, start: number, seconds: number,
    volume: number, output: AudioNode = source) {
    const gain = new GainNode(context, { gain: 0 });
    gain.gain.setValueAtTime(0, start);
    gain.gain.linearRampToValueAtTime(volume, start + 0.004);
    gain.gain.exponentialRampToValueAtTime(0.0005, start + Math.max(seconds, 0.01));
    output.connect(gain).connect(context.destination);
    source.start(start);
    source.stop(start + seconds);
  }
}
