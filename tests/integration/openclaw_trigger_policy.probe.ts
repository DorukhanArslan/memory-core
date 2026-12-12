import fs from "node:fs/promises";
import path from "node:path";
import { it } from "vitest";
import { normalizePluginConfig } from "./config.js";
import { isEnabledForAgent } from "./session-policy.js";
import { selectStrongTriggerMatches, buildTriggerRecallContext } from "./trigger-recall.js";

it("measures the optional Active Memory trigger on unconfigured and enrolled agents", async () => {
  const root = process.env.TRIGGER_POLICY_DIR!;
  const fixture = JSON.parse(await fs.readFile(path.join(root, "trigger.json"), "utf8"));
  const candidates = fixture.notes.map(row => ({reference:{providerId:"markdown",id:row.id},excerpt:row.text,
    score:0.5,automaticRecall:{eligible:row.trusted,triggers:fixture.trigger,projectKeys:row.projects}}));
  const select = (agents, active) => {
    const config = normalizePluginConfig({agents});
    return isEnabledForAgent(config,"main") ?
      buildTriggerRecallContext(selectStrongTriggerMatches(fixture.message,candidates,active)) ?? null : null;
  };
  await fs.writeFile(path.join(root,"native.json"),JSON.stringify({
    unconfigured:select([],[]), peer:select(["other"],[]), enabled:select(["main"],[]),
    project:select(["main"],["orchard"])}));
});
