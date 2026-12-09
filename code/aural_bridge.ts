// Authors: Mithuna Murugesh, Hemnaath Balasubramani, Brevinh Pham
// What it does: Runs Aural's own TypeScript: 'build' makes the exact prompt Aural would send, 'parse' reads the model's reply and computes the score with Aural's rule. Nothing here re-implements Aural.
// Output: JSONL of prompt messages (build) or parsed scores (parse); called by grade.py.
// Pipeline: Stage 2 (Condition A, text grading): variants -> Aural's grader -> scores -> analysis.
//
// calls Aural's own TS for the prompt / json parsing / score so we use exactly what Aural ships
// build: {id, title, question, answer, criteria?} -> {id, messages}
// parse: {id, raw} -> {id, ok, parsed, overall_score, error}
// AURAL_DIR = aural checkout (default ..)

import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const auralDir = resolve(process.env.AURAL_DIR ?? resolve(import.meta.dirname, ".."));
const load = (rel: string) => import(pathToFileURL(resolve(auralDir, rel)).href);

const [mode, inPath, outPath] = process.argv.slice(2);
if (!mode || !inPath || !outPath) {
  console.error("usage: aural_bridge.ts build|parse <in.jsonl> <out.jsonl>");
  process.exit(2);
}

const rows = readFileSync(inPath, "utf8")
  .split("\n")
  .filter((l) => l.trim())
  .map((l) => JSON.parse(l));

let out: unknown[];

if (mode === "build") {
  const { buildSummaryPrompt } = await load("src/lib/ai/prompts/summary.ts");
  out = rows.map((r) => ({
    id: r.id,
    // same args as /api/ai/summarize: one question turn + one answer turn
    messages: buildSummaryPrompt(
      r.title,
      [
        { role: "assistant", content: r.question },
        { role: "user", content: r.answer },
      ],
      null,
      // only set for the --rubric ablation
      r.criteria ?? null,
      [{ text: r.question, order: 1, type: "OPEN_ENDED" }],
      "en",
      null,
      null,
    ),
  }));
} else if (mode === "parse") {
  const { extractJson } = await load("src/lib/ai/extract-json.ts");
  const { getSessionOverallScore } = await load("src/lib/session-score.ts");
  out = rows.map((r) => {
    try {
      const parsed = extractJson(r.raw);
      return { id: r.id, ok: true, parsed, overall_score: getSessionOverallScore(parsed), error: null };
    } catch (e) {
      return { id: r.id, ok: false, parsed: null, overall_score: null, error: String(e) };
    }
  });
} else {
  console.error(`unknown mode: ${mode}`);
  process.exit(2);
}

writeFileSync(outPath, out.map((o) => JSON.stringify(o)).join("\n") + "\n");
