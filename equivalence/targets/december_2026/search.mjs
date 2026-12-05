// Invoke the real search tool and retain its original unprojected response for each call.
import fs from "node:fs";
import path from "node:path";
import { runSearchContract } from "../../search-contract.mjs";
import { runSearchContractRuntime, runSearchContractHelperRuntime } from "../../search-contract-runtime.mjs";

export async function observeSearch({operation, input}, {importReference, packageRoot, temporary, evidence}) {
  if (operation === "search-contract") return runSearchContract(input, importReference);
  const options = {
    runtimeRoot: packageRoot, evidenceDirectory: temporary, stateDirectory: path.join(temporary, "state"),
    configPath: path.join(temporary, "openclaw.json"), openclawVersion: "v2026.12.3",
  };
  const run = operation === "search-contract-runtime" ? runSearchContractRuntime : runSearchContractHelperRuntime;
  const result = await run(input, options);
  [evidence.diagnostic] = JSON.parse(fs.readFileSync(path.join(temporary, "native-raw.json")));
  return result;
}
