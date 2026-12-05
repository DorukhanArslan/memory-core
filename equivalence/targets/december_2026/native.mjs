// December transports keep the original registered inputs and return complete observations.
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { observeEntryMemory } from "./entry-memory.mjs";
import { observeEntryProvider } from "./entry-provider.mjs";
import { observeBudget } from "./memory-budget.mjs";
import { observeApplyFamily } from "./promotion-apply.mjs";
import { runDurableSessionRuntime } from "../../durable-session-runtime.mjs";
import { runDreamLightRuntime } from "../../dream-light-runtime.mjs";
import { runEngineNumericBoundaries } from "../../engine-numeric-boundaries.mjs";
import { observeRecallSignals } from "./recall-signals.mjs";
import { promotionRanking } from "./promotion-ranking.mjs";
import { observeSearch } from "./search.mjs";
import { runExactPathPriority } from "../../exact-path-priority.mjs";
import { runExactPathRuntime } from "../../exact-path-runtime.mjs";
import { observeGet } from "./get.mjs";
import { runSessionProjection } from "./transcript-projection.mjs";
import { runTranscriptBoundaryRuntime } from "../../transcript-boundary-runtime.mjs";
import { runStorageDiscovery } from "../../storage-discovery.mjs";
import { runEngineUnicodeCollation } from "../../engine-unicode-collation.mjs";
import { runIncrementalIndex } from "../../incremental-index.mjs";
import { runIndexLifecycle } from "../../index-lifecycle.mjs";
import { runIndexPublication } from "../../index-publication.mjs";
import { runMarkdownChunking } from "../../markdown-chunking.mjs";
import { lexical } from "./lexical.mjs";
import { bootstrap } from "./bootstrap.mjs";
import { hybridScoring } from "./hybrid-scoring.mjs";
import { vectorScoring } from "./storage-search.mjs";
import { install } from "./source-loader.mjs";
import { observeRecoveryArtifact } from "./recovery-artifacts.mjs";
import { observeRecoveryIndex } from "./recovery-index.mjs";
import { observeFlushUsage } from "./flush-usage.mjs";
import { observeFlushContract } from "./flush-contract.mjs";
import { observeForgetLineage } from "./forget-lineage.mjs";

const [checkout, packageRoot] = process.argv.slice(2);
const {importReference, sources, installed} = install(checkout, packageRoot);
const fromRelease = relative => import(pathToFileURL(path.join(packageRoot, "dist", relative)).href);
const publicSdk = name => fromRelease("plugin-sdk/" + name + ".js");

// A December publication receives the schema of the admitted staging database.
async function publicationMetadata(sourcePath) {
  const worker = await publicSdk("sqlite-worker-runtime");
  const tables = await publicSdk("memory-core-host-engine-schema");
  const db = worker.openNodeSqliteDatabase(sourcePath, {readOnly: true});
  try {
    worker.admitSqliteSchema(db);
    const sql = worker.getAdmittedSqliteSchemaFacts(db).tableSql;
    return {sourceSchema: {
      fts: sql.get(tables.MEMORY_INDEX_FTS_TABLE) ?? null,
      paths: sql.get(tables.MEMORY_INDEX_PATHS_FTS_TABLE) ?? null,
      vector: sql.get(tables.MEMORY_INDEX_VECTOR_TABLE) ?? null,
    }};
  } finally {
    db.close();
  }
}

async function observe(definition, evidence) {
  const {operation, input} = definition;
  switch (operation) {
    case "recovery-artifact-repair-runtime":
      return observeRecoveryArtifact(definition, {checkout, packageRoot, importReference, fromRelease, publicSdk, evidence});
    case "recovery-index-repair-runtime":
      return observeRecoveryIndex(definition, {checkout, packageRoot, importReference, fromRelease, publicSdk, evidence});
    case "entry-memory-publication-runtime":
    case "entry-session-publication-runtime":
      return observeEntryMemory(input, {fromRelease, evidence});
    case "entry-provider-preparation-runtime":
      return observeEntryProvider(input, {fromRelease, importReference, evidence});
    case "flush-trigger-runtime":
      return observeFlushUsage(definition, {fromRelease, evidence});
    case "flush-contract":
      return observeFlushContract(input, importReference, evidence);
    case "forget-boundaries-runtime":
    case "forget-lineage-runtime":
      return observeForgetLineage(definition, {packageRoot, evidence});
    case "durable-session-runtime":
      return runDurableSessionRuntime(input, {
        runtimeRoot: packageRoot, evidenceDirectory: process.cwd(), openclawVersion: "v2026.12.3",
      });
    case "dream-light-runtime":
      return runDreamLightRuntime(input, {
        runtimeRoot: packageRoot, evidenceDirectory: process.cwd(), openclawVersion: "v2026.12.3",
      });
    case "deep-consolidation-runtime":
    case "promotion-apply-family-runtime":
      return observeApplyFamily(definition, packageRoot, evidence, installed);
    case "exact-path-priority": {
      const owners = new Set();
      const source = name => { owners.add(name); return importReference(name); };
      const result = await runExactPathPriority(input, source, { decemberSdk: publicSdk });
      evidence.sourceImports = [...owners].sort();
      return result;
    }
    case "exact-path-runtime": {
      const result = await runExactPathRuntime(input, {runtimeRoot: packageRoot, evidenceDirectory: process.cwd()});
      [evidence.diagnostic] = JSON.parse(fs.readFileSync("native-raw.json", "utf8"));
      return result;
    }
    case "memory-budget-runtime":
    case "memory-budget-apply-runtime":
      return observeBudget({operation, input}, {packageRoot, temporary: process.cwd(), evidence});
    case "engine-numeric-boundaries": {
      const owners = new Set();
      const load = name => { owners.add(name); return importReference(name); };
      const result = await runEngineNumericBoundaries(input, load);
      evidence.sourceImports = [...owners].sort();
      return result;
    }
    case "recall-signals-runtime":
      return observeRecallSignals(input, fromRelease, publicSdk, evidence);
    case "promotion-ranking-runtime":
      return promotionRanking(input, fromRelease, publicSdk, evidence);
    case "search-contract":
    case "search-contract-runtime":
    case "search-contract-helper-runtime":
      return observeSearch({operation, input}, {importReference, packageRoot, temporary: process.cwd(), evidence});
    case "get-contract":
    case "get-contract-runtime":
    case "get-contract-helper-runtime":
      return observeGet({operation, input}, {importReference, packageRoot, temporary: process.cwd(), evidence});
    case "engine-unicode-collation": {
      const owners = new Set();
      const load = name => { owners.add(name); return importReference(name); };
      const merged = (args, src) => hybridScoring(args, src, publicSdk);
      const result = await runEngineUnicodeCollation(input, load, merged);
      evidence.sourceImports = [...owners].sort();
      evidence.unicodeRuntime = {icu: process.versions.icu, unicode: process.versions.unicode,
        locale: Intl.Collator().resolvedOptions().locale};
      return result;
    }
    case "session-projection":
      return runSessionProjection(input, importReference, publicSdk, evidence);
    case "transcript-boundary-runtime":
      return runTranscriptBoundaryRuntime(input, {
        runtimeRoot: packageRoot, evidenceDirectory: process.cwd(), openclawVersion: "v2026.12.3",
      });
    case "bootstrap-budget":
      return bootstrap(input, fromRelease);
    case "storage-discovery":
      return runStorageDiscovery(input, (owner) => {
        if (owner !== "packages/memory-host-sdk/src/host/internal.ts") {
          throw Error("Unexpected discovery source binding");
        }
        return publicSdk("memory-core-host-runtime-files");
      }, {recordDiagnostic: value => { evidence.diagnostic = value; }});
    case "markdown-chunking":
      return runMarkdownChunking(input, importReference);
    case "vector-scoring":
      return vectorScoring(input, importReference);
    case "hybrid-scoring":
      return hybridScoring(input, importReference, publicSdk);
    case "incremental-index":
      return runIncrementalIndex(input, owner => {
        if (owner !== "packages/memory-host-sdk/src/host/internal.ts") throw Error("Unexpected source snapshot binding");
        return publicSdk("memory-core-host-engine-fs");
      });
    case "published-headings-runtime":
    case "index-lifecycle-runtime": {
      const result = await runIndexLifecycle(input, {
        runtimeRoot: packageRoot, evidenceDirectory: process.cwd(), openclawVersion: "v2026.12.3",
      });
      evidence.diagnostic = JSON.parse(fs.readFileSync("native-raw.json","utf8"));
      if (operation === "published-headings-runtime") {
        return {provider:result.provider, snapshots:result.snapshots.map(({label,error,state}) => ({label,error,chunks:state.chunks}))};
      }
      return result;
    }
    case "index-publication":
      return runIndexPublication(input, importReference, { preparePublication: publicationMetadata });
    default:
      return lexical(operation, input, evidence.witnesses, importReference);
  }
}

function describeError(error) {
  const description = {name: error?.name, message: String(error?.message ?? error)};
  if (typeof error?.code === "string") description.code = error.code;
  if (typeof error?.toJSON === "function") description.details = error.toJSON();
  if (error?.cause && error.cause !== error) {
    description.cause = {name: error.cause.name, message: String(error.cause.message ?? error.cause)};
  }
  return description;
}

const rows = [];
for (const definition of JSON.parse(fs.readFileSync(0, "utf8"))) {
  const evidence = {witnesses: []};
  try {
    const result = await observe(definition, evidence);
    rows.push({id: definition.id, ok: true, result, evidence});
  } catch (error) {
    rows.push({id: definition.id, ok: false, error: describeError(error), evidence});
  }
}
const preserveNumber = (_key, value) => typeof value === "number" && !Number.isFinite(value)
  ? {number: String(value)} : value;
process.stdout.write(JSON.stringify({
  rows, sources: Object.fromEntries(sources), installed: Object.fromEntries(installed),
  node: process.version,
}, preserveNumber));
