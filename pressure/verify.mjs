import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {join} from "node:path";
import {play} from "./engine.mjs";

const folder = process.argv[2];
if (!folder) throw Error("Usage: node pressure/verify.mjs DATA_DIRECTORY");
const cases = new Map();
const csv = readFileSync(new URL("../results/pressure-sweep.csv", import.meta.url), "utf8");
for (const row of csv.trim().split(/\r?\n/).slice(1)) {
    const [dataset, scenario, , baselineWrites, filterWrites, , , combinedWrites, priorWrites,
           baselineHit, filterHit, combinedHit, priorHit] = row.split(",");
    cases.set(dataset + "/" + scenario, [baselineWrites, filterWrites, combinedWrites, priorWrites,
                                        baselineHit, filterHit, combinedHit, priorHit].map(Number));
}
const rule = {band:1024, cohort:1, gap:2048};
const confirmed = new Set();
for (const source of ["kimi", "hermes", "pi", "swe_smith", "open_hands_60s"]) {
    const data = JSON.parse(readFileSync(join(folder, source + ".json"), "utf8"));
    for (const scenario of data.schedules) {
        const limit = data.limits[1];
        const runs = [
            play(data, scenario, {}, limit, false),
            play(data, scenario, {filterOnDown:true, hbmOnlyMarks:true}, limit),
            play(data, scenario, {...rule, filterOnDown:true}, limit),
            play(data, scenario, rule, limit),
        ];
        const actual = [
            ...runs.map(run => run.writes),
            ...runs.map(run => 12800 * run.hit.reduce((a,b) => a+b,0) / data.tokens),
        ];
        const key = source + "/" + scenario.name;
        const expected = cases.get(key);
        assert(expected && !confirmed.has(key), key);
        assert(actual.every((value, index) => Math.abs(value - expected[index]) < 1e-10), key);
        confirmed.add(key);
    }
    console.log(source + ": " + data.schedules.length + " schedules verified");
}
assert.equal(confirmed.size, cases.size);
