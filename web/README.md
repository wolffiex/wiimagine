# Game renderer

Draws games in Chrome with Three.js, using hand poses from the Python controller process. The messages are defined in `../docs/protocol.md`.

```sh
npm install
npm run mock        # a stand-in for the controller process, on port 8765
npm run dev         # http://127.0.0.1:5173
npm run typecheck
npm test
npm run screens -- <folder> [game]
```

Start either the mock or the real controller process, since both use port 8765.

| URL parameter | Meaning |
|---|---|
| `game=hand` | Which file in `src/games/` to run. Default `hand`. |
| `debug=1` | Show frame times, pose rate and lost poses. The D key toggles it. |
| `port=8765` | Controller process port. |

The C key centers the hand, as pressing A on the remote does.

Chrome blocks sound until a key press or click. On the TV, start it with `--autoplay-policy=no-user-gesture-required`.

## Writing a game

A game is one file, `src/games/<name>.ts`. Its default export receives a `Kit` and returns an object with an `update` function, which runs once per animation frame. All types and their units are in `src/runtime/game.ts`.

This game rings a bell when the hand reaches a ball:

```ts
import * as THREE from 'three';
import type { Game, Kit } from '../runtime/game';

export default function bell({ scene, sound, rumble, event }: Kit): Game {
  scene.add(new THREE.HemisphereLight('white', 'gray', 3));
  const ball = new THREE.Mesh(new THREE.SphereGeometry(0.08), new THREE.MeshLambertMaterial({ color: 'gold' }));
  ball.position.set(0.25, 0.1, 0);
  const hand = new THREE.Mesh(new THREE.BoxGeometry(0.04, 0.03, 0.15), new THREE.MeshLambertMaterial());
  scene.add(ball, hand);
  let touching = false;

  return {
    update({ position, rotation }) {
      hand.position.copy(position);
      hand.quaternion.copy(rotation);
      const near = position.distanceTo(ball.position) < 0.1;
      if (near && !touching) {
        sound.tone(880, 0.5);
        rumble(80);
        event('bell_rung');
      }
      touching = near;
    },
  };
}
```

`Kit`, given once at the start:

- `scene`, `camera`: Three.js objects. The runtime draws them and frees everything in the scene afterwards.
- `hud`: a full-screen HTML element for scores and text.
- `sound.tone(hz, seconds, options)` and `sound.noise(seconds, options)`.
- `rumble(ms)`, `event(name, data)`, `center()`.

`Frame`, given to every `update`:

- `position`, `rotation`, `gyro`, `acc`: the newest pose. These objects are reused, so copy any value you keep.
- `held`, `pressed`: sets of buttons down now, and buttons that went down since the last frame.
- `centered`: the origin was just reset, so `position` may have jumped.
- `connected`: false while the remote is away. The last pose stays in place.
- `time`, `dt`: seconds since the game started and since the last frame.

Saving the file restarts the game without dropping the controller connection. An error stops the game and appears on screen until the file is fixed.

`createGripHand()` in `src/models/grip-hand.ts` builds the hand holding the remote, for any game that wants it.

The TV computer has a small integrated GPU. Use one shadow-casting light with a 1024 shadow map, and merge parts that move together.
