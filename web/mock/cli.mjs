/** `npm run mock`: loop a tour of the hand game at 100 poses per second. */
import { startMock } from './server.mjs';
import { tour } from './tour.mjs';

const mock = await startMock({ port: Number(process.env.PORT ?? 8765) });
console.log(`Mock controller on ws://127.0.0.1:${mock.port}`);

const start = performance.now();
let sent = 0;
setInterval(() => {
  // Timers drift, so send however many poses are due.
  for (; sent < (performance.now() - start) / 10; sent++) mock.pose(tour(sent / 100));
}, 5);

let logged = 0;
setInterval(() => {
  for (; logged < mock.received.length; logged++) console.log(JSON.stringify(mock.received[logged]));
}, 100);
