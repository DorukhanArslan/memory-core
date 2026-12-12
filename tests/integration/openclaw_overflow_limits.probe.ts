import fs from "node:fs/promises";
import path from "node:path";
import { it } from "vitest";
import { createCompactionRequestBudget } from "../sessions/compaction/request-budget.js";
import { recoverEmbeddedRunOverflow } from "./run/overflow-context-recovery.js";
import { estimateLlmBoundaryTokenPressure } from "./run/preemptive-compaction.js";
import { makeAttemptResult } from "./run.overflow-compaction.fixture.js";

it("measures the fixed and pending foreground limits", async () => {
  const root = process.env.OVERFLOW_LIMIT_DIR!;
  const {requests,cases,histories} = JSON.parse(await fs.readFile(path.join(root,"limits.json"),"utf8"));
  const pressure = histories.map(messages => estimateLlmBoundaryTokenPressure({messages,prompt:"continue"}));
  const estimates = requests.map(({system,tools,prompt}) => {
    const b = createCompactionRequestBudget({contextWindow:1000,reserveTokens:0,systemPrompt:system,tools,pendingPrompt:prompt});
    return [b.fixedTokens,b.pendingTokens];
  });
  const rows = [];
  for (const row of cases) {
    const state = {overflowCompactionAttempts:0,compactionRequestBudget:{fixedTokens:row.fixed,pendingTokens:row.pending}};
    const metadata = {replaySafe:!row.unsafe,hadPotentialSideEffects:Boolean(row.unsafe)};
    const attempt = makeAttemptResult({currentAttemptReplayMetadata:metadata,
      ...(row.mid ? {preflightRecovery:{source:"mid-turn",route:"compact"}} : {})});
    let continued = false;
    const out = await recoverEmbeddedRunOverflow({attempt,aborted:false,signalOwnedInterruption:false,
      promptError:"Context window exceeded: requested 12000 tokens",genericCompactionRecoveryAllowed:true,
      contextTokenBudget:1000,attemptCompactionCount:1,state,assertRecoveryActive(){},markOwnedTranscriptRetry(){},
      prepareCurrentTranscriptRetry(){continued=true;},getActiveSession:()=>({file:"fixture"}),
      modelSelection:{provider:"openai",model:"fixture"},runParams:{runId:row.name,sessionId:"orchard"}});
    rows.push([row.name,out.action,out.userText??null,continued,state.overflowCompactionAttempts]);
  }
  await fs.writeFile(path.join(root,"native.json"),JSON.stringify({estimates,rows,pressure}));
});
