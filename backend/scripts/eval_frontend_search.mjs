/**
 * Evaluate frontend/src/lib/fuzzySearch.ts against the curated query benchmark
 * exported by backend/scripts/eval_xml_matching.py.
 *
 * Usage:
 *   node backend/scripts/eval_frontend_search.mjs --input <dir>/frontend_search_input.json --output-dir <dir>
 *
 * Uses esbuild already bundled inside frontend/node_modules (no extra dependencies).
 */

import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath, pathToFileURL } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, "../..");
const require = createRequire(import.meta.url);

function parseArgs(argv) {
  const args = {};
  for (let i = 2; i < argv.length; i++) {
    if (argv[i] === "--input") args.input = argv[++i];
    else if (argv[i] === "--output-dir") args.outputDir = argv[++i];
  }
  if (!args.input || !args.outputDir) {
    console.error("Usage: node backend/scripts/eval_frontend_search.mjs --input <file> --output-dir <dir>");
    process.exit(1);
  }
  return args;
}

async function loadFuzzySearch() {
  const esbuildPath = path.join(repoRoot, "frontend", "node_modules", "esbuild");
  const esbuild = require(esbuildPath);
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "reorder-fe-eval-"));
  const outfile = path.join(tmpDir, "fuzzySearch.mjs");
  try {
    await esbuild.build({
      entryPoints: [path.join(repoRoot, "frontend", "src", "lib", "fuzzySearch.ts")],
      bundle: true,
      format: "esm",
      platform: "node",
      outfile,
    });
    const mod = await import(pathToFileURL(outfile).href);
    return { mod, tmpDir };
  } catch (err) {
    fs.rmSync(tmpDir, { recursive: true, force: true });
    throw err;
  }
}

function scoreHits(hits, spec, topK) {
  const top = hits.slice(0, topK);
  const mustAny = (spec.mustMatchAny ?? []).map((p) => p.toLowerCase());
  const mustNot = (spec.mustNotMatchAny ?? []).map((p) => p.toLowerCase());
  let relevant = 0;
  let distractors = 0;
  for (const h of top) {
    const blob = `${h.itemNo} ${h.description}`.toLowerCase();
    const isBad = mustNot.some((p) => blob.includes(p));
    const isGood = mustAny.length === 0 || mustAny.some((p) => blob.includes(p));
    if (isBad) distractors++;
    else if (isGood) relevant++;
  }
  const precisionAtK =
    top.length > 0 ? Number((relevant / top.length).toFixed(3)) : spec.kind === "negative" ? 1.0 : 0.0;
  const passed =
    spec.kind === "negative" ? top.length === 0 : top.length > 0 && distractors === 0 && relevant === top.length;
  return { evaluated: top.length, relevant, distractors, precisionAtK, passed };
}

async function main() {
  const args = parseArgs(process.argv);
  const payload = JSON.parse(fs.readFileSync(args.input, "utf8"));
  const topK = payload.topK ?? 10;
  const { mod, tmpDir } = await loadFuzzySearch();

  try {
    const { prepareSearchQuery, fuzzyMatchScore } = mod;
    const results = [];
    let totalLatencyMs = 0;

    for (const spec of payload.queries) {
      const t0 = performance.now();
      const prep = prepareSearchQuery(spec.query, payload.dictionary);
      const hits = [];
      for (const it of payload.items) {
        const score = fuzzyMatchScore(
          spec.query,
          it.itemNo,
          it.normalizedDescription,
          it.description,
          payload.dictionary,
          prep
        );
        if (score > 0) {
          hits.push({ score, itemNo: it.itemNo, cat: it.cat, description: it.description });
        }
      }
      hits.sort((a, b) => b.score - a.score || a.itemNo.localeCompare(b.itemNo));
      const dt = Number((performance.now() - t0).toFixed(1));
      totalLatencyMs += dt;
      const scored = scoreHits(hits, spec, topK);
      results.push({
        category: spec.category,
        kind: spec.kind ?? "positive",
        query: spec.query,
        totalMatches: hits.length,
        latencyMs: dt,
        ...scored,
        topHits: hits.slice(0, 5),
      });
    }

    const pos = results.filter((r) => r.kind !== "negative");
    const neg = results.filter((r) => r.kind === "negative");
    const summary = {
      label: payload.label,
      totalQueries: results.length,
      positiveQueries: pos.length,
      negativeQueries: neg.length,
      passedQueries: results.filter((r) => r.passed).length,
      meanPrecisionAtK: pos.length
        ? Number((pos.reduce((acc, r) => acc + r.precisionAtK, 0) / pos.length).toFixed(3))
        : 0,
      zeroHitPositiveQueries: pos.filter((r) => r.totalMatches === 0).length,
      queriesWithDistractors: pos.filter((r) => r.distractors > 0).length,
      totalLatencyMs: Number(totalLatencyMs.toFixed(1)),
      topK,
    };

    fs.mkdirSync(args.outputDir, { recursive: true });
    fs.writeFileSync(
      path.join(args.outputDir, "frontend_search_summary.json"),
      JSON.stringify({ summary, results }, null, 2) + "\n"
    );

    const lines = [
      `# Frontend Search Benchmark (${payload.label})`,
      "",
      "| Metric | Value |",
      "| --- | ---: |",
      `| Queries | ${summary.totalQueries} (${summary.positiveQueries} pos / ${summary.negativeQueries} neg) |`,
      `| Strict pass count | ${summary.passedQueries}/${summary.totalQueries} |`,
      `| Mean Precision@${topK} | ${summary.meanPrecisionAtK} |`,
      `| Zero-hit positive queries | ${summary.zeroHitPositiveQueries} |`,
      `| Queries with distractors | ${summary.queriesWithDistractors} |`,
      `| Total latency (ms) | ${summary.totalLatencyMs} |`,
      "",
      "## Per-Query Results",
    ];
    for (const r of results) {
      const status = r.passed ? "PASS" : "CHECK";
      lines.push(
        `- [${status}] (${r.category}) \`${r.query}\`: hits=${r.totalMatches}, P@${topK}=${r.precisionAtK}, distractors=${r.distractors}, ${r.latencyMs}ms`
      );
      for (const h of r.topHits.slice(0, 3)) {
        lines.push(`  - [${h.score}] \`${h.itemNo}\` [${h.cat}]: ${h.description}`);
      }
    }
    fs.writeFileSync(path.join(args.outputDir, "frontend_search_report.md"), lines.join("\n") + "\n");
    console.log(JSON.stringify(summary, null, 2));
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
