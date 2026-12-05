// The packaged tool runs on isolated real workspaces; direct helpers execute the original source.
import fs from "node:fs";
import path from "node:path";
import { runGetContract } from "../../get-contract.mjs";
import { runGetContractRuntime, runGetContractHelperRuntime } from "../../get-contract-runtime.mjs";

export async function observeGet({operation, input}, {importReference, packageRoot, temporary, evidence}) {
  if (operation === "get-contract") return runGetContract(input, importReference);
  if (input.readRace || !["get-contract-runtime", "get-contract-helper-runtime"].includes(operation)) {
    throw Error("Unsupported file read operation in this release measurement");
  }
  if (!path.isAbsolute(temporary) || !path.isAbsolute(packageRoot)) throw Error("Absolute case roots are required");
  const cfg = {
    runtimeRoot: packageRoot,
    evidenceDirectory: temporary,
    stateDirectory: path.join(temporary, "state"),
    configPath: path.join(temporary, "openclaw.json"),
    openclawVersion: "v2026.12.3",
  };
  const run = operation === "get-contract-runtime" ? runGetContractRuntime : runGetContractHelperRuntime;
  const result = await run(input, cfg);
  const [raw] = JSON.parse(fs.readFileSync(path.join(temporary, "native-raw.json")));
  evidence.diagnostic = raw;
  return result;
}
