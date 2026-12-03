// Calls Aural's own TypeScript so the grading prompt, JSON parsing and score rule
// are exactly what Aural ships. Nothing here re-implements Aural logic.
//
//   tsx aural_bridge.ts build <in.jsonl> <out.jsonl>
//     in:  {"id", "title", "question", "answer"} per line
//     out: {"id", "messages"}   (the messages Aural would send to the LLM)
//
//   tsx aural_bridge.ts parse <in.jsonl> <out.jsonl>
//     in:  {"id", "raw"}        (raw LLM output)
//     out: {"id", "ok", "parsed", "overall_score", "error"}
//
// AURAL_DIR points at the Aural checkout (default: this repo, one level up).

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
    // Same shape Aural's /api/ai/summarize route passes in: one interviewer turn
    // (the question) and one participant turn (the answer); no objective, no
    // assessment criteria, one OPEN_ENDED question, language "en" (Aural's default).
    messages: buildSummaryPrompt(
      r.title,
      [
        { role: "assistant", content: r.question },
        { role: "user", content: r.answer },
      ],
      null,
      null,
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
