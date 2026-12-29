/** WebSocket client for docs/protocol.md. Keeps only the newest pose. */

export type Button =
  | 'a' | 'b' | '1' | '2' | 'plus' | 'minus' | 'home' | 'up' | 'down' | 'left' | 'right';

export interface Pose {
  seq: number;
  t: number;
  position: [number, number, number];
  rotation: [number, number, number, number];
  gyro: [number, number, number];
  acc: [number, number, number];
  buttons: Button[];
}

export interface Status {
  connected: boolean;
  calibrated: boolean;
  message: string;
}

const RETRY_MS = 1000;

export class Connection {
  open = false;
  source = '';
  tracker = '';
  /** Null until the controller process has reported it on this connection. */
  status: Status | null = null;
  /** Newest pose. Kept after a disconnect, so the game holds still. */
  pose: Pose | null = null;
  poseArrived = 0;
  /** Messages missing from the pose sequence, and how many separate gaps they made. */
  lost = 0;
  gaps = 0;

  onChange: () => void = () => {};

  #socket: WebSocket | null = null;
  #arrivals: number[] = [];
  #pressed = new Set<Button>();
  #centerAnnounced = false;
  #centered = false;
  #lastSeq: number | null = null;

  constructor(readonly url: string) {
    this.#connect();
  }

  send(message: { type: string; [key: string]: unknown }) {
    if (this.#socket?.readyState === WebSocket.OPEN) this.#socket.send(JSON.stringify(message));
  }

  /** Button presses and centering since the last call, so none fall between two frames. */
  takeEdges() {
    const edges = { pressed: this.#pressed, centered: this.#centered };
    this.#pressed = new Set();
    this.#centered = false;
    return edges;
  }

  /** Poses received during the last second. */
  poseRate(now: number) {
    while (this.#arrivals.length && this.#arrivals[0] < now - 1000) this.#arrivals.shift();
    return this.#arrivals.length;
  }

  #connect() {
    const socket = new WebSocket(this.url);
    this.#socket = socket;
    socket.onopen = () => {
      this.open = true;
      this.#lastSeq = null;
      this.onChange();
    };
    socket.onmessage = (event) => {
      try {
        this.#receive(JSON.parse(event.data));
      } catch (error) {
        console.error('Bad controller message', event.data, error);
      }
    };
    socket.onclose = () => {
      this.open = false;
      this.status = null;
      this.#releaseButtons();
      this.onChange();
      setTimeout(() => this.#connect(), RETRY_MS);
    };
  }

  #receive(message: any) {
    switch (message.type) {
      case 'pose':
        this.#receivePose(message);
        break;
      case 'hello':
        this.source = message.source;
        this.tracker = message.tracker;
        this.onChange();
        break;
      case 'status':
        this.status = message;
        if (!message.connected) this.#releaseButtons();
        this.onChange();
        break;
      case 'centered':
        // Reported to the game with the next pose, the first one in the new origin.
        this.#centerAnnounced = true;
        break;
    }
  }

  #receivePose(pose: Pose) {
    const now = performance.now();
    if (this.#lastSeq !== null && pose.seq > this.#lastSeq + 1) {
      this.gaps++;
      this.lost += pose.seq - this.#lastSeq - 1;
    }
    this.#lastSeq = pose.seq;
    for (const button of pose.buttons) {
      if (!this.pose?.buttons.includes(button)) this.#pressed.add(button);
    }
    if (this.#centerAnnounced) {
      this.#centerAnnounced = false;
      this.#centered = true;
    }
    this.pose = pose;
    this.poseArrived = now;
    this.#arrivals.push(now);
    if (this.#arrivals.length > 1000) this.#arrivals.shift();
  }

  #releaseButtons() {
    if (this.pose) this.pose = { ...this.pose, buttons: [] };
  }
}
