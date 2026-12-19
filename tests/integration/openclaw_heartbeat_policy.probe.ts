import fs from "node:fs/promises";
import path from "node:path";
import { it } from "vitest";
import { prepareAgentRunTerminalReply } from "../agents/agent-run-terminal-reply.js";
import { sanitizeAssistantVisibleStreamText } from "../agents/embedded-agent-utils.js";
import { parseReplyDirectives } from "../auto-reply/reply/reply-directives.js";
import { createReplyOperation } from "../sessions/session-controller.operation.js";
import { isCronWithinActiveHours } from "./active-hours.js";
import { markCronJobActive, markCronJobWaitingForIdle, resetCronActiveJobs } from "./active-jobs.js";
import { makeCronJob } from "./delivery.test-helpers.js";
import { isCronExecutionIdle } from "./execution-idle.js";
import { normalizeDirectCronDeliveryPayloads } from "./isolated-agent/delivery-payload-normalization.js";
import { resolveCronPayloadOutcome } from "./isolated-agent/helpers.js";
import type { CronActiveHours } from "./types-shared.js";

function directReply(rawText: string) {
  const prepared = prepareAgentRunTerminalReply({ rawText });
  const { text } = parseReplyDirectives(sanitizeAssistantVisibleStreamText(prepared.text));
  const outcome = resolveCronPayloadOutcome({
    payloads: [{ text }],
    terminalReplyDisposition: prepared.terminalReply.disposition,
    finalAssistantVisibleText: text,
    preferFinalAssistantVisibleText: true,
  });
  if (outcome.deliveryDisposition.kind !== "visible") return null;
  const delivery = normalizeDirectCronDeliveryPayloads(outcome);
  return delivery.kind === "deliver" ? delivery.payload[0]?.text : null;
}

it("checks idle admission, active windows and direct cron replies", async () => {
  const root = process.env.HEARTBEAT_POLICY_DIR!;
  const cases: {
    replies: string[];
    sessions: string[];
    windows: [CronActiveHours, number][];
    userZone: string;
  } = JSON.parse(await fs.readFile(path.join(root, "cases.json"), "utf8"));
  const job = makeCronJob({ agentId: "main", sessionTarget: "session:agent:main:main", idleOnly: true });
  const idle = () => isCronExecutionIdle({}, job, "main");
  const replies = cases.sessions.map((sessionKey, index) =>
    createReplyOperation({ sessionKey, sessionId: String(index), resetTriggered: false }),
  );
  try {
    const sessions = [idle()];
    while (replies.length) {
      replies.pop()!.complete();
      sessions.push(idle());
    }
    markCronJobActive(job.id, { agentId: "main" });
    markCronJobActive("sibling", { agentId: "other" });
    const sibling = idle();
    const peer = markCronJobActive("peer", { agentId: "main" });
    const running = idle();
    const resume = markCronJobWaitingForIdle(peer);
    const waiting = idle();
    resume();
    const windows = cases.windows.map(([hours, now]) =>
      isCronWithinActiveHours(hours, now, cases.userZone),
    );
    const jobs = [sibling, running, waiting, idle()];
    const result = { sessions, jobs, windows, replies: cases.replies.map(directReply) };
    await fs.writeFile(path.join(root, "native.json"), JSON.stringify(result));
  } finally {
    for (const reply of replies) reply.complete();
    resetCronActiveJobs();
  }
});
