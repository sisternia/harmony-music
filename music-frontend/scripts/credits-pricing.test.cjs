const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

// Load pure TS helper by stripping type annotations safely for node:test without build step
function loadCreditsModule() {
  const srcPath = path.join(__dirname, "..", "src", "features", "user", "studio", "utils", "credits.ts");
  const raw = fs.readFileSync(srcPath, "utf8");
  // Transpile minimal TS syntax via TypeScript compiler already installed in devDependencies
  const ts = require("typescript");
  const out = ts.transpileModule(raw, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  });
  const mod = { exports: {} };
  const sandbox = { module: mod, exports: mod.exports, console };
  vm.runInNewContext(out.outputText, sandbox, { filename: srcPath });
  return mod.exports;
}

const credits = loadCreditsModule();

test("duration tier scales every 4 minutes and caps at 10x", () => {
  assert.equal(credits.computeDurationTier(null, "transcribe"), 1);
  assert.equal(credits.computeDurationTier(0, "transcribe"), 1);
  assert.equal(credits.computeDurationTier(240, "transcribe"), 1);
  assert.equal(credits.computeDurationTier(241, "transcribe"), 2);
  assert.equal(credits.computeDurationTier(480, "transcribe"), 2);
  assert.equal(credits.computeDurationTier(481, "transcribe"), 3);
  assert.equal(credits.computeDurationTier(1080, "transcribe"), 5);
  assert.equal(credits.computeDurationTier(99999, "transcribe"), 10);
  // Flat job kinds stay 1x
  assert.equal(credits.computeDurationTier(1080, "style"), 1);
  assert.equal(credits.computeDurationTier(1080, "retranscribe"), 1);
});

test("estimateJobCreditsLocal matches backend duration-based formula", () => {
  const shortTrans = credits.estimateJobCreditsLocal("transcribe", { durationSec: 185 });
  assert.equal(shortTrans.credits, 5);
  assert.equal(shortTrans.tier, 1);

  const longTrans = credits.estimateJobCreditsLocal("transcribe", { durationSec: 540 });
  assert.equal(longTrans.credits, 15);
  assert.equal(longTrans.tier, 3);
  assert.match(longTrans.summaryText, /15 credit/);
  assert.match(longTrans.summaryText, /bậc 3x/);

  const gen2Short = credits.estimateJobCreditsLocal("generate", { count: 2, durationSec: 120 });
  assert.equal(gen2Short.credits, 4);

  const gen2Long = credits.estimateJobCreditsLocal("generate", { count: 2, durationSec: 300 });
  assert.equal(gen2Long.credits, 8);
  assert.equal(gen2Long.tier, 2);

  const songscriptLong = credits.estimateJobCreditsLocal("songscription", { durationSec: 360 });
  assert.equal(songscriptLong.credits, 8);
});

test("formatVnd formats Vietnamese currency cleanly", () => {
  assert.equal(credits.formatVnd(0), "0đ");
  assert.equal(credits.formatVnd(149000), "149.000đ");
});

