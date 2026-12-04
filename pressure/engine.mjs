import {readFileSync, writeFileSync} from "node:fs";
import {join, dirname} from "node:path";
import {fileURLToPath} from "node:url";

const out = dirname(fileURLToPath(import.meta.url));
const read = (file) => JSON.parse(readFileSync(join(out, file), "utf8"));

class Tier {
    constructor(n, name, state) {
        this.name = name;
        this.state = state;
        this.prev = new Int32Array(n);
        this.next = new Int32Array(n);
        this.first = -1;
        this.last = -1;
        this.size = 0;
    }
    remove(b) {
        const before = this.prev[b], after = this.next[b];
        if (before < 0) this.first = after;
        else this.next[before] = after;
        if (after < 0) this.last = before;
        else this.prev[after] = before;
        this.state[b] = 0;
        this.size--;
    }
    append(b) {
        this.prev[b] = this.last;
        this.next[b] = -1;
        if (this.last < 0) this.first = b;
        else this.next[this.last] = b;
        this.last = b;
        this.state[b] = this.name;
        this.size++;
    }
}

export function play(data, scenario, rule, limit, useMarks = true, target = -1, profile = null) {
    const n = data.blocks, scopeCount = data.groups;
    const resident = new Uint8Array(n);
    const marked = new Set();
    const hbm = new Tier(n, 1, resident), dram = new Tier(n, 2, resident);
    const positions = new Int32Array(n);
    const owner = new Int32Array(n);
    const current = new Int32Array(n);
    const touched = new Int32Array(n);
    const matches = new Uint32Array(n);
    const lastPrompt = Array.from({length: scopeCount}, () => []);
    const snapshots = new Int32Array(scopeCount);
    const endpoints = new Int32Array(scopeCount);
    const lastTime = new Float64Array(scopeCount).fill(-Infinity);
    const interval = new Float64Array(scopeCount).fill(15000);
    const until = new Float64Array(scopeCount).fill(-Infinity);
    const count = new Int32Array(scopeCount);
    const pending = new Int32Array(scopeCount);
    const hit = [], unlimited = [];
    const transitions = [];
    const status = [];
    let writes = 0, drops = 0, avoids = 0, eventIndex = 0;
    let changes = 0;
    const seen = new Uint8Array(n);
    const events = [];
    if (rule.pending) {
        const offsets = new Map();
        scenario.order.forEach((row, i) => offsets.set(data.rows[row][0], scenario.times[i]-data.raw[row]));
        for (const [g, t, d] of data.tools) {
            if (offsets.has(g)) events.push([t+offsets.get(g),g,d]);
        }
        events.sort((a,b) => a[0]-b[0]);
    }

    for (let slot = 0; slot < scenario.order.length; slot++) {
        const [group, prompt, marks, normal, tool] = data.rows[scenario.order[slot]];
        const now = scenario.times[slot], tick = slot + 1;
        if (target >= 0) status.push(resident[target]);
        while (eventIndex < events.length && events[eventIndex][0] < now) {
            const [,g,delta] = events[eventIndex++];
            pending[g] += delta;
        }
        if (useMarks) {
            for (const block of marks) {
                if (resident[block] && (!rule.hbmOnlyMarks || resident[block] === 1)) marked.add(block);
            }
        }
        let prefix = 0, ideal = 0;
        const old = lastPrompt[group];
        for (let pos=0; pos<prompt.length; pos++) {
            const b = prompt[pos], tier = resident[b];
            if (tier && prefix === pos) prefix++;
            if (seen[b] && ideal === pos) ideal++;
            if (tier === 1) hbm.remove(b);
            if (tier === 2) dram.remove(b);
            seen[b] = 1;
            current[b] = tick;
            touched[b] = tick;
            positions[b] = pos;
            owner[b] = group;
            marked.delete(b);
            if (normal) matches[b] += old[pos] === b;
        }
        if (normal) {
            if (count[group] > 0) {
                const gap = Math.max(1000, now - lastTime[group]);
                interval[group] = count[group] === 1 ? gap : 0.75*interval[group] + 0.25*gap;
            }
            count[group]++;
            lastTime[group] = now;
            lastPrompt[group] = prompt;
            until[group] = -Infinity;
        }
        if (prefix > ideal) throw Error("Hit exceeded the infinite-cache prefix");
        hit.push(prefix);
        unlimited.push(ideal);

        const spill = Math.max(0, prompt.length - data.limits[0]);
        const incoming = [];
        let hNeed = Math.max(0, hbm.size + prompt.length - spill - data.limits[0]);
        if (hNeed && marked.size && !rule.filterOnDown) {
            for (let b=hbm.first; b>=0 && hNeed; b=hbm.next[b]) {
                if (marked.delete(b)) {
                    if (b === target) transitions.push({slot, now, action:"evict_hbm", reason:"marked"});
                    hbm.remove(b);
                    hNeed--;
                    avoids++;
                }
            }
        }
        while (hNeed--) {
            const block = hbm.first;
            hbm.remove(block);
            if (rule.filterOnDown && marked.delete(block)) {
                if (block === target) transitions.push({slot, now, action:"evict_hbm", reason:"marked_on_down"});
                avoids++;
                continue;
            }
            incoming.push(block);
            if (block === target) transitions.push({slot, now, action:"down", reason:"LRU"});
            current[block] = tick;
        }
        for (let i=0; i<spill; i++) incoming.push(prompt[i]);
        writes += incoming.length;
        let need = Math.max(0, dram.size + incoming.length - limit);
        drops += need;
        if (need && marked.size && !rule.hbmOnlyMarks) {
            for (let b=dram.first; b>=0 && need; b=dram.next[b]) {
                if (marked.delete(b)) {
                    if (b === target) transitions.push({slot, now, action:"evict_dram", reason:"marked"});
                    dram.remove(b);
                    need--;
                }
            }
        }
        const incumbents = Math.min(need, dram.size);
        if (incumbents && rule.ttl && !rule.band) {
            for (let b=dram.first; b>=0 && need; b=dram.next[b]) {
                if (until[owner[b]] <= now || lastPrompt[owner[b]][positions[b]] !== b) {
                    dram.remove(b);
                    need--;
                }
            }
        } else if (incumbents && rule.band) {
            const selectionStart = profile ? performance.now() : 0;
            const candidates = [];
            const end = Math.min(dram.size, incumbents + rule.band);
            let b = dram.first;
            let ageStart = 0;
            for (let rank=0; rank<end; rank++, b=dram.next[b]) {
                const g = owner[b], pos = positions[b], path = lastPrompt[g];
                let score = rank;
                if (rule.tail) score -= rule.tail*Math.min(1, pos/Math.max(1,path.length-1));
                if (rule.history) score += rule.history*Math.min(1, matches[b]/3);
                if (rule.offpath && path[pos] !== b) score -= rule.offpath;
                if (rule.gap && path[pos] === b) {
                    if (snapshots[g] !== tick) {
                        let i=0;
                        while (i < path.length && (resident[path[i]] || current[path[i]] === tick)) i++;
                        endpoints[g]=i;
                        snapshots[g]=tick;
                    }
                    // A block behind an existing gap cannot contribute to the active prefix.
                    const end = endpoints[g];
                    if (pos >= end) score -= rule.gap*(rule.orphanScale ?? 1);
                    else if (!rule.common || matches[b] > 0) {
                        score += (rule.bonusScale ?? 1)*rule.gap*Math.min(1,(end-pos)/256);
                    }
                }
                if (rule.activity) {
                    const idle = (now-lastTime[g])/Math.max(1000,interval[g]);
                    score += rule.activity/(1+idle);
                }
                if (rule.pending && pending[g] > 0 && path[pos] === b) score += rule.pending;
                if (rule.toolBias && until[g] > now && path[pos] === b) score += rule.toolBias;
                if (rule.cohort) {
                    if (rank === 0 || touched[b] !== touched[dram.prev[b]]) ageStart = rank;
                    score += rule.cohort*(ageStart-rank-Math.min(256,pos)/512);
                }
                candidates.push([score,rank,b]);
            }
            const sortStart = profile ? performance.now() : 0;
            candidates.sort((a,b) => a[0]-b[0] || a[1]-b[1]);
            if (profile) {
                const finish = performance.now();
                profile(candidates.length, finish-sortStart, finish-selectionStart);
            }
            if (target >= 0) {
                const ranked = candidates.findIndex((r) => r[2] === target);
                if (ranked >= incumbents) {
                    const [score, candidateRank] = candidates[ranked];
                    transitions.push({slot, now, action:"keep_dram", candidateRank, scoredRank:ranked,
                                      requestedSlots:incumbents, score, position:positions[target],
                                      prefixBefore:endpoints[owner[target]], activePath:lastPrompt[owner[target]][positions[target]]===target});
                }
            }
            for (let i=0;i<incumbents;i++) {
                if (candidates[i][1] >= incumbents) changes++;
                if (candidates[i][2] === target) transitions.push({slot, now, action:"evict_dram", reason:"rank", candidateRank:candidates[i][1], score:candidates[i][0]});
                dram.remove(candidates[i][2]);
                need--;
            }
        }
        const ordinaryNeed = need;
        while (need && dram.first >= 0) {
            const block = dram.first;
            if (block === target) transitions.push({slot, now, action:"evict_dram", reason:"LRU",
                                                        candidateRank:ordinaryNeed-need, requestedSlots:ordinaryNeed});
            dram.remove(block);
            need--;
        }
        for (let i=need; i<incoming.length; i++) dram.append(incoming[i]);
        for (let i=spill; i<prompt.length; i++) hbm.append(prompt[i]);
        if (normal && tool && (rule.ttl || rule.toolBias)) until[group]=now+60000;
        if (hbm.size > data.limits[0] || dram.size > limit) throw Error("Capacity exceeded");
    }
    return {hit,unlimited,writes,drops,avoids,changes,transitions,status};
}

const sum = a => a.reduce((x,y) => x+y,0);
const csv = rows => [Object.keys(rows[0]).join(","), ...rows.map(r => Object.values(r).join(","))].join("\n")+"\n";

function main() {
    const [stage, ...datasets] = process.argv.slice(2);
    const config = read("config.json");
    const rules = config[stage];
    const capSweep = stage.endsWith("stress");
    const results = [];
    for (const dataset of datasets) {
        const data = read(dataset+".json");
        const source = stage === "fresh" ? read("fresh_schedules.json")[dataset] : data.schedules;
        const schedules = source.filter(s => {
            if (["development","ablation","second_pass"].includes(stage)) return s.stage === "development";
            if (capSweep) return ["1min","10min","1min_seed11","archived","original"].includes(s.name);
            return true;
        });
        for (const scenario of schedules) {
            for (const gb of capSweep ? [50,100,300] : [200]) {
                const cap = gb === 200 ? data.limits[1] : Math.floor(gb*1e9/(128*90*1024));
                const base = play(data, scenario, {}, cap);
                const pure = play(data, scenario, {}, cap, false);
                const b = sum(base.hit), i = sum(base.unlimited);
                if (scenario.expected && gb === 200 && base.hit.some((k,j) => k !== scenario.expected[j])) {
                    const j=base.hit.findIndex((k,j) => k !== scenario.expected[j]);
                    throw Error(`${dataset} ${scenario.name} slot ${j}: ${base.hit[j]} vs ${scenario.expected[j]}`);
                }
                for (const [policy, rule] of Object.entries(rules)) {
                    const r = play(data,scenario,rule,cap);
                    const h = sum(r.hit);
                    let gain=0,loss=0,improved=0,worse=0;
                    r.hit.forEach((x,j) => {
                        const delta = x-base.hit[j];
                        if (delta > 0) {gain+=delta; improved++;}
                        if (delta < 0) {loss-=delta; worse++;}
                    });
                    const pct = x => x*12800/data.tokens;
                    results.push({dataset,scenario:scenario.name,stage:scenario.stage,gb,policy,
                                  pure_pct:pct(sum(pure.hit)),base_pct:pct(b),pct:pct(h),unlimited_pct:pct(i),
                                  net:h-b,delta_pp:pct(h-b),gain,loss,improved,worse,writes:r.writes,
                                  base_writes:base.writes,capacity_drops:r.drops,changed_choices:r.changes});
                }
            }
            console.log(dataset,scenario.name);
        }
        writeFileSync(join(out,`${stage}_${dataset}.csv`), csv(results.filter(r => r.dataset === dataset)));
    }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) main();
