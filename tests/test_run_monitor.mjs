import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const source = await readFile(new URL("../src/freight_intelligence/static/run-monitor.js", import.meta.url));
const { watchRun } = await import(`data:text/javascript;base64,${source.toString("base64")}`);

function fakeClock(limit) {
  let now = 0;
  const messages = [];
  return { messages, clock: () => now, limit,
    onProgress: message => messages.push(message), sleep: async ms => { now += ms; } };
}

test("reports progress and returns the saved run", async () => {
  const clock = fakeClock(45_000);
  const responses = [{ status: "running", stage: "weather_and_prices" }, { status: "complete", run_id: "run-a" }];
  assert.deepEqual(await watchRun(async () => responses.shift(), clock), { status: "complete", run_id: "run-a" });
  assert.match(clock.messages[0], /Collecting forecasts/);
});

test("pauses on the local deadline while the server job remains active", async () => {
  const clock = fakeClock(2000);
  let calls = 0;
  const result = await watchRun(async () => {
    calls += 1;
    return { status: "running", stage: "routing_and_roads" };
  }, clock);
  assert.deepEqual(result, { status: "paused", reason: "slow" });
  assert.equal(calls, 2);
});

test("gives a history recovery outcome if the server no longer knows the job", async () => {
  const clock = fakeClock(45_000);
  const result = await watchRun(async () => { throw Object.assign(new Error(), { status: 404 }); }, clock);
  assert.deepEqual(result, { status: "missing" });
  assert.deepEqual(clock.messages, []);
});

test("retries transient failures, then returns a connection pause or a terminal server result", async () => {
  const clock = fakeClock(45_000);
  assert.deepEqual(await watchRun(async () => { throw new Error("offline"); }, clock),
    { status: "paused", reason: "connection" });
  assert.equal(clock.messages.length, 3);
  const second = fakeClock(45_000);
  let attempts = 0;
  const failure = { status: "failed", message: "Provider result unavailable." };
  const result = await watchRun(async () => {
    if (!attempts++) throw new Error("interrupted");
    return failure;
  }, second);
  assert.deepEqual(result, failure);
});
