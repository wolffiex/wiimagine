# Controller messages

The Python controller process serves JSON text messages at `ws://127.0.0.1:8765`. It listens only on this computer and rejects web pages whose origin is not `localhost` or `127.0.0.1`.

Axes: x right, y up, z toward the player. The remote points along -z in its own axes. Units are seconds, metres, radians per second, and g for acceleration.

## From the controller

`hello`, once on connection:

```json
{"type": "hello", "version": 1, "source": "live", "tracker": "physical"}
```

`source` is `live`, `replay` or `simulated`.

`pose`, for every sensor sample:

```json
{"type": "pose", "seq": 412, "t": 8123.4567, "position": [0.1, 0.02, -0.05],
 "rotation": [0, 0, 0, 1], "gyro": [0, 0, 0], "acc": [0, 1, 0], "buttons": ["a"]}
```

- `seq` increases by one per sample. A game that falls behind skips old poses, so gaps are normal.
- `t` is when the sample arrived, from Python's `time.monotonic()`.
- `position` is hand movement since the last centering.
- `rotation` is a quaternion in x, y, z, w order, from remote axes to world axes.
- `buttons` lists held buttons: `a b 1 2 plus minus home up down left right`.

`status`, on connection and on change:

```json
{"type": "status", "connected": true, "calibrated": true, "message": ""}
```

`calibrated` means the gyro's resting error has been measured, which takes one second of stillness after connecting.

`centered`, after the origin and heading are reset. This follows a `center` request, a press of A, a new connection, or calibration.

```json
{"type": "centered", "t": 8123.4567}
```

`pong`, in reply to `ping`, with the same `id` and the current `t`.

## From the game

```json
{"type": "center"}
{"type": "rumble", "ms": 80}
{"type": "ping", "id": 7}
{"type": "event", "name": "target_hit", "data": {"target": 1}}
```

Events are saved in the recording beside the sensor samples. Both sides ignore message types and fields they do not recognize.
