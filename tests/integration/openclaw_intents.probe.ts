import fs from "node:fs/promises";
import path from "node:path";
import { it, vi } from "vitest";
import { resolveOpenClawAgentSqlitePath } from "openclaw/plugin-sdk/sqlite-runtime";
import { closeOpenClawAgentDatabasesAsync, closeOpenClawStateDatabaseAsync } from "openclaw/plugin-sdk/sqlite-runtime-testing";
import { createStandingIntentExecutor } from "./standing-intents-tool.js";
import { buildStandingIntentContext, matchStandingIntents } from "./standing-intents.js";

it("creates, matches, lists and cancels durable reminders", async () => {
  const root = process.env.INTENT_CASE_DIR!;
  const f = JSON.parse(await fs.readFile(path.join(root,"fixture.json"),"utf8"));
  for (const agentId of new Set<string>(f.steps.map(step => step.agent ?? "main"))) {
    await fs.mkdir(path.dirname(resolveOpenClawAgentSqlitePath({agentId})), {recursive:true});
  }
  const names = new Map<string,string>();
  const ids = new Map<string,string>();
  const observed = [];
  try {
    for (const step of f.steps) {
      const agentId = step.agent ?? "main";
      const actor = f.actors[step.actor ?? "owner"];
      const now = f.start + step.time;
      vi.spyOn(Date,"now").mockReturnValue(now);
      const execute = createStandingIntentExecutor({agentId, ...actor, sourceSessionId:"source"});
      const call = async (args) => {
        const result = await execute("tool",args);
        return JSON.parse(result.content.find(row => row.type === "text")!.text);
      };
      if (step.action === "reopen") {
        await closeOpenClawAgentDatabasesAsync();
        continue;
      }
      if (step.action === "create") {
        const result = await call({action:"create",...step.params});
        names.set(result.intent.id,step.label); ids.set(step.label,result.intent.id);
        observed.push({...result,intent:{...result.intent,id:step.label}});
      } else if (step.action === "match") {
        const matched = await matchStandingIntents({agentId,...actor,channel:actor.conversationId,
          prompt:step.text,nowMs:now});
        observed.push({records:matched.map(r=>({...r,id:names.get(r.id)})),context:buildStandingIntentContext(matched)??""});
      } else if (step.action === "list") {
        const result=await call({action:"list",...step.params});
        observed.push(result.intents.map(r=>({...r,id:names.get(r.id)})));
      } else {
        const result=await call({action:"cancel",id:ids.get(step.label)});
        observed.push({...result,intent:result.intent?{...result.intent,id:step.label}:null});
      }
    }
    await fs.writeFile(path.join(root,"observed.json"),JSON.stringify(observed));
  } finally {
    vi.restoreAllMocks();
    await closeOpenClawAgentDatabasesAsync();
    await closeOpenClawStateDatabaseAsync();
  }
},120_000);
