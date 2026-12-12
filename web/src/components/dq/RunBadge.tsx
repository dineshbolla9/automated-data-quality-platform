import type { LatestRun, Run } from "@/lib/api";

/** Status of a check: queued / running / failed to run, or PASS / FAIL against the ruleset's threshold. */
export default function RunBadge({ run }: { run: Pick<Run | LatestRun, "status" | "passed"> }) {
  if (run.status === "succeeded") {
    return run.passed ? <span className="status pass">PASS</span> : <span className="status fail">FAIL</span>;
  }
  const label = { queued: "Queued", running: "Running…", failed: "Could not run" }[run.status];
  return <span className={`status ${run.status}`}>{label}</span>;
}
