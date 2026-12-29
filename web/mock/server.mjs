/** Development stand-in for the Python controller process. Follows docs/protocol.md. */
import { WebSocketServer } from 'ws';

const now = () => performance.now() / 1000;

export function poseAt(position = [0, 0, 0], rotation = [0, 0, 0, 1], buttons = []) {
  return { position, rotation, gyro: [0, 0, 0], acc: [0, 1, 0], buttons };
}

/**
 * Start a server. Pass port 0 for any free port.
 * `received` collects every message from the game, for tests.
 */
export async function startMock({ port = 0, source = 'simulated', tracker = 'mock' } = {}) {
  const server = new WebSocketServer({
    host: '127.0.0.1',
    port,
    verifyClient: ({ origin }) =>
      !origin || ['localhost', '127.0.0.1'].includes(URL.parse(origin)?.hostname ?? ''),
  });
  await new Promise((resolve, reject) => server.once('listening', resolve).once('error', reject));

  let seq = 0;
  let origin = [0, 0, 0];
  let lastRaw = [0, 0, 0];
  let status = { connected: true, calibrated: true, message: '' };
  const received = [];
  let connections = 0;

  const broadcast = (message) => {
    const text = JSON.stringify(message);
    for (const client of server.clients) if (client.readyState === client.OPEN) client.send(text);
  };
  const center = () => {
    origin = lastRaw;
    broadcast({ type: 'centered', t: now() });
  };

  server.on('connection', (socket) => {
    connections++;
    const send = (message) => socket.send(JSON.stringify(message));
    send({ type: 'hello', version: 1, source, tracker });
    send({ type: 'status', ...status });
    socket.on('message', (data) => {
      const message = JSON.parse(String(data));
      received.push(message);
      if (message.type === 'ping') send({ type: 'pong', id: message.id, t: now() });
      if (message.type === 'center') center();
    });
  });

  return {
    port: server.address().port,
    received,
    get connections() {
      return connections;
    },
    /** Send one pose; see poseAt. */
    pose(pose) {
      lastRaw = pose.position;
      const position = pose.position.map((value, axis) => value - origin[axis]);
      broadcast({ type: 'pose', seq: seq++, t: now(), ...pose, position });
    },
    /** Pretend this many poses were lost on the way. */
    skip(count) {
      seq += count;
    },
    status(change) {
      status = { ...status, ...change };
      broadcast({ type: 'status', ...status });
    },
    center,
    async close() {
      for (const client of server.clients) client.terminate();
      await new Promise((resolve) => server.close(resolve));
    },
  };
}
