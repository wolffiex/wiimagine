/** Everything a game sees. Documented in README.md. */
import type { PerspectiveCamera, Quaternion, Scene, Vector3 } from 'three';
import type { Button } from './connection';
import type { Sound } from './sound';

export type { Button };

/** Given to a game once, when it starts. */
export interface Kit {
  /** Empty scene. The runtime draws it every frame and frees its contents afterwards. */
  scene: Scene;
  /** Starts at (0, 0.6, 1.4) looking at the origin. */
  camera: PerspectiveCamera;
  /** Full-screen HTML layer for scores and text, emptied when the game ends. */
  hud: HTMLElement;
  sound: Sound;
  /** Shake the remote. */
  rumble(ms: number): void;
  /** Save something that happened in the recording. */
  event(name: string, data?: Record<string, unknown>): void;
  /** Make the current hand position the origin, as pressing A does. */
  center(): void;
}

/** The newest controller state, read once per animation frame. Reused: copy values you keep. */
export interface Frame {
  /** Seconds since the game started. */
  time: number;
  /** Seconds since the previous frame, at most 0.1. */
  dt: number;
  /** Hand movement since centering, in metres: x right, y up, z toward the player. */
  position: Vector3;
  /** From remote axes to world axes. The remote points along its own -z. */
  rotation: Quaternion;
  /** Turn rate in remote axes, radians per second. */
  gyro: Vector3;
  /** Accelerometer reading in remote axes, in g. At rest it reads 1 g upward. */
  acc: Vector3;
  /** Buttons down now. */
  held: ReadonlySet<Button>;
  /** Buttons that went down since the previous frame. */
  pressed: ReadonlySet<Button>;
  /** True on the first frame after the origin was reset; position may have jumped. */
  centered: boolean;
  /** False while the remote or the controller process is away. The last pose is kept. */
  connected: boolean;
}

export interface Game {
  /** Called once per animation frame, just before drawing. */
  update(frame: Frame): void;
  /** Only needed for things outside kit.scene and kit.hud, such as timers. */
  dispose?(): void;
}

/** A game module's default export. */
export type StartGame = (kit: Kit) => Game;
