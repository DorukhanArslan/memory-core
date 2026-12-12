import fs from "node:fs/promises";
import path from "node:path";
import { expect, it, vi } from "vitest";
import * as events from "../auto-reply/reply/session-event-handoff.js";
import { setRuntimeConfigSnapshot } from "../config/runtime-snapshot.js";
import { loadExactSessionEntry } from "../config/sessions/session-accessor.js";
import { replaceSessionEntrySync } from "../config/sessions/session-accessor.sqlite-entry.js";
import { claimAgentRunContext, releaseAgentRunContext } from "../infra/agent-run-registry.js";
import { ensureGatewayOwnerProfile, ensureProfileForEmail } from "../state/user-profiles.js";
import { withOpenClawTestState } from "../test-utils/openclaw-test-state.js";
import { createContext } from "./server-plugin-in-process-dispatch.test-support.js";
import { persistGatewaySessionLifecycleEvent } from "./session-lifecycle-state.js";
import { persistRunningSessionsForRestart, resumeMarkedSessions } from "./session-restart-resume.js";

it.each(["owner", "unprivileged"])("recovers the recorded recipient with %s authority", async kind => {
  const root = process.env.RESTART_RECIPIENT_DIR!;
  const fixture = JSON.parse(await fs.readFile(path.join(root, "sessions.json"), "utf8"));
  await withOpenClawTestState({scenario: "minimal"}, async () => {
    const cfg = {agents: {entries: {main: {}}}, cron: {enabled: false}};
    setRuntimeConfigSnapshot(cfg);
    const person = kind === "owner" ? ensureGatewayOwnerProfile("Restart owner") :
      ensureProfileForEmail("restart-member@example.test");
    const targets = fixture.map(row => ({agentId:"main", sessionKey:row.key, sessionId:row.id}));
    for (const [i,target] of targets.entries()) {
      replaceSessionEntrySync(target, {sessionId:target.sessionId, updatedAt:Date.now()+i,
        createdActor:{type:"human", source:"profile", id:person.id}});
    }
    const [original] = targets;
    await persistGatewaySessionLifecycleEvent({sessionKey:original.sessionKey, event:{
      runId:"original-work", sessionId:original.sessionId, ts:Date.now(), data:{phase:"start",startedAt:Date.now()}}});
    const claim = claimAgentRunContext("original-live", original, {trackOwner:true, ownsContext:true});
    try {await persistRunningSessionsForRestart({cfg});}
    finally {releaseAgentRunContext("original-live", claim);}
    expect(targets.map(t => Boolean(loadExactSessionEntry(t)?.entry.resumeAfterRestart))).toEqual([true,false,false]);

    // Capture the actual handoff after discovery, principal authorization and incarnation checks.
    const handoff = vi.spyOn(events, "enqueueSessionEventForHost").mockReturnValue({id:"resume",
      accepted:Promise.resolve({ok:true}), settled:Promise.resolve({status:"completed",executionStarted:true,delivered:false}),
      cancel:() => false});
    const received = () => handoff.mock.calls.map(([,opts]) => opts.sessionKey);
    const warn = vi.fn();
    try {
      const start = async () => {
        const context = createContext([], () => cfg);
        context.resolveGatewayContext = () => context;
        await resumeMarkedSessions({context, signal:new AbortController().signal, log:{warn}});
      };
      await start();
      const first = received();
      await start();
      if (kind === "owner") expect(warn).not.toHaveBeenCalled();
      else expect(warn).toHaveBeenCalledWith(expect.stringContaining("no current run authority"));
      await fs.writeFile(path.join(root,kind+".json"),JSON.stringify({first,afterRestart:received()}));
    } finally {handoff.mockRestore();}
  });
}, 90000);
