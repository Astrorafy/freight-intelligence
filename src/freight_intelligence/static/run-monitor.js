const waits = [1800, 3600, 7200];

export const runStage = job => ({
  starting: "Starting the local comparison",
  routing_and_roads: "Checking truck routes and road restrictions",
  weather_and_prices: "Collecting forecasts and checking fuel price inputs",
  comparison: "Comparing exposure, arrival times and trip costs",
  saving: "Saving the report and source evidence"
}[job.stage] ?? "Processing the comparison");

export async function watchRun(read, { onProgress, sleep, clock = Date.now, limit = 45_000 }) {
  const deadline = clock() + limit;
  let failures = 0;
  while (clock() < deadline) {
    let job;
    try {
      job = await read();
      if (!["running", "failed", "complete"].includes(job?.status)) throw new Error("Unrecognized run status");
      failures = 0;
    } catch (error) {
      if (error.status === 404) return { status: "missing" };
      failures += 1;
      if (failures > waits.length) return { status: "paused", reason: "connection" };
      onProgress("Connection interrupted. Retrying the status check…");
      await sleep(Math.min(waits[failures - 1], Math.max(0, deadline - clock())));
      continue;
    }
    if (job.status !== "running") return job;
    onProgress(runStage(job) + "…");
    await sleep(Math.min(waits[0], Math.max(0, deadline - clock())));
  }
  return { status: "paused", reason: "slow" };
}
