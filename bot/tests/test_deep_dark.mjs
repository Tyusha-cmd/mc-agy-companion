// Pure Node ESM unit tests for Deep Dark / Sculk / Warden avoidance (v4.1.2)
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { Vec3 } from 'vec3';
import {
  DEEP_DARK_BLOCKS,
  SurvivalReflex,
  detectDeepDarkThreat,
  hardenMovements,
  isPosInDeepDark,
} from '../src/reflex.js';

function makeMockBot(overrides = {}) {
  const controlStates = {};
  let goalSet = null;
  let pvpStopped = false;
  return {
    controlStates,
    getGoal: () => goalSet,
    wasPvpStopped: () => pvpStopped,
    entity: {
      position: new Vec3(0, -40, 0),
      effects: {},
      isOnFire: false,
      ...(overrides.entity || {}),
    },
    game: { dimension: 'minecraft:overworld', ...(overrides.game || {}) },
    entities: overrides.entities || {},
    health: 20,
    food: 20,
    oxygenLevel: 20,
    isSleeping: false,
    registry: {
      blocksByName: Object.fromEntries(
        [...DEEP_DARK_BLOCKS, 'cobblestone', 'dirt', 'netherrack', 'lava', 'flowing_lava', 'fire', 'soul_fire', 'magma_block', 'cactus', 'sweet_berry_bush', 'powder_snow', 'wither_rose', 'campfire', 'soul_campfire'].map((n, i) => [n, { id: i + 10 }])
      ),
      biomes: { 183: { id: 183, name: 'deep_dark' }, 1: { id: 1, name: 'plains' } },
      ...(overrides.registry || {}),
    },
    inventory: {
      items: () => [],
      emptySlotCount: () => 20,
      slots: {},
    },
    blockAt: overrides.blockAt || (() => ({ name: 'deepslate', biome: { name: 'plains', id: 1 } })),
    findBlock: overrides.findBlock || (() => null),
    setControlState: (k, v) => { controlStates[k] = v; },
    pvp: { stop: () => { pvpStopped = true; }, target: null },
    pathfinder: { setGoal: (g) => { goalSet = g; }, isMoving: () => false },
    world: overrides.world || { getBiome: () => 1 },
  };
}

function makeMockStore() {
  const events = [];
  return {
    connected: true,
    inDeepDark: false,
    config: { survivalReflexes: true },
    activeTask: null,
    reflexStats: { deepDarkAvoids: 0, creeperDodges: 0, lavaEscapes: 0, unstucks: 0, itemsCollected: 0, lastReflex: '' },
    events,
    recordReflex(k, label) {
      if (k && k in this.reflexStats) this.reflexStats[k] += 1;
      this.reflexStats.lastReflex = label;
    },
    emitEvent(kind, text) { events.push({ kind, text }); },
    getWaypoint: () => null,
    findOwnerEntity: () => null,
  };
}

// 1. hardenMovements blocks all DEEP_DARK_BLOCKS in both blocksToAvoid AND blocksCantBreak
{
  class FakeMovements {
    constructor() {
      this.blocksToAvoid = new Set();
      this.blocksCantBreak = new Set();
    }
  }
  const bot = makeMockBot();
  const mv = hardenMovements(bot, FakeMovements);
  for (const name of DEEP_DARK_BLOCKS) {
    const id = bot.registry.blocksByName[name].id;
    assert.ok(mv.blocksToAvoid.has(id), `blocksToAvoid missing ${name}`);
    assert.ok(mv.blocksCantBreak.has(id), `blocksCantBreak missing ${name}`);
  }
  console.log('PASS: hardenMovements protects all 7 Deep Dark blocks (avoid + cantBreak)');
}

// 2. detectDeepDarkThreat: normal cave -> null; Warden / shrieker / sensor / darkness / biome (name & ID) / sculk -> detected
{
  const normal = makeMockBot();
  assert.equal(detectDeepDarkThreat(normal, new Vec3(0, -40, 0)), null);

  const wardenBot = makeMockBot({
    entities: { w1: { name: 'warden', position: new Vec3(18, -40, 0) } },
  });
  const wRes = detectDeepDarkThreat(wardenBot, new Vec3(0, -40, 0));
  assert.equal(wRes?.level, 'warden');

  const shriekerBot = makeMockBot({
    findBlock: ({ maxDistance, matching }) => {
      const b = { name: 'sculk_shrieker', position: new Vec3(6, -40, 0) };
      return maxDistance >= 10 && matching(b) ? b : null;
    },
  });
  assert.equal(detectDeepDarkThreat(shriekerBot, new Vec3(0, -40, 0))?.level, 'shrieker');

  const sensorBot = makeMockBot({
    findBlock: ({ maxDistance, matching }) => {
      const b = { name: 'sculk_sensor', position: new Vec3(5, -40, 0) };
      return maxDistance >= 10 && matching(b) ? b : null;
    },
  });
  assert.equal(detectDeepDarkThreat(sensorBot, new Vec3(0, -40, 0))?.level, 'shrieker');

  const darknessBot = makeMockBot({
    entity: { position: new Vec3(0, -40, 0), effects: { 33: { id: 33 } } },
  });
  assert.equal(detectDeepDarkThreat(darknessBot, new Vec3(0, -40, 0))?.level, 'darkness');

  const biomeNameBot = makeMockBot({
    blockAt: () => ({ name: 'deepslate', biome: { name: 'deep_dark', id: 183 } }),
  });
  assert.equal(detectDeepDarkThreat(biomeNameBot, new Vec3(0, -40, 0))?.level, 'biome');

  const biomeIdBot = makeMockBot({
    blockAt: () => ({ name: 'deepslate' }),
    world: { getBiome: () => 183 },
  });
  assert.equal(detectDeepDarkThreat(biomeIdBot, new Vec3(0, -40, 0))?.level, 'biome');

  const sculkBot = makeMockBot({
    findBlock: ({ maxDistance, matching }) => {
      const b = { name: 'sculk', position: new Vec3(4, -40, 0) };
      return maxDistance >= 5 && matching(b) ? b : null;
    },
  });
  assert.equal(detectDeepDarkThreat(sculkBot, new Vec3(0, -40, 0))?.level, 'sculk');
  console.log('PASS: detectDeepDarkThreat (warden / shrieker / sensor / darkness / biome / sculk / normal)');
}

// 3. SurvivalReflex.tick() stealth retreat: sneak=true, sprint=false, stops pvp & noisy skills, retreats farther, releases sneak once clear
{
  let threatPresent = true;
  let noisyStopped = false;
  const bot = makeMockBot({
    entities: { w1: { name: 'warden', position: new Vec3(10, -40, 0) } },
  });
  const store = makeMockStore();
  const skills = { stopIfNoisy: () => { noisyStopped = true; } };
  const reflex = new SurvivalReflex(() => bot, store, () => null, () => skills);

  const handled = reflex.tick();
  assert.equal(handled, true);
  assert.equal(store.inDeepDark, true);
  assert.equal(bot.controlStates.sneak, true);
  assert.equal(bot.controlStates.sprint, false);
  assert.equal(bot.wasPvpStopped(), true);
  assert.equal(noisyStopped, true);
  assert.equal(store.reflexStats.deepDarkAvoids, 1);
  assert.equal(store.events[0]?.kind, 'deep_dark_avoid');

  const goal = bot.getGoal();
  assert.ok(goal, 'retreat goal must be set');
  const distBefore = bot.entity.position.distanceTo(new Vec3(10, -40, 0));
  const distGoal = new Vec3(goal.x, goal.y, goal.z).distanceTo(new Vec3(10, -40, 0));
  assert.ok(distGoal > distBefore, `retreat goal (${distGoal}) must be farther from Warden than start (${distBefore})`);

  // Clear threat & expire sneak window -> sneak released
  threatPresent = false;
  bot.entities = {};
  reflex._deepDarkSneakUntil = Date.now() - 1;
  reflex._lastDeepDarkScanAt = 0;
  reflex.tick();
  assert.equal(store.inDeepDark, false);
  assert.equal(bot.controlStates.sneak, false);
  assert.equal(threatPresent, false);
  console.log('PASS: SurvivalReflex stealth sneak retreat, noisy-task pause, and clean sneak release');
}

// 4. isPosInDeepDark flags ore near shrieker, allows normal deepslate ore
{
  const unsafeOreBot = makeMockBot({
    findBlock: ({ point, matching, maxDistance }) => {
      const s = { name: 'sculk_shrieker', position: new Vec3(20, -50, 20) };
      if (point.distanceTo(s.position) <= maxDistance && matching(s)) return s;
      return null;
    },
  });
  assert.equal(isPosInDeepDark(unsafeOreBot, new Vec3(24, -50, 20)), true);
  assert.equal(isPosInDeepDark(unsafeOreBot, new Vec3(80, -50, 80)), false);
  console.log('PASS: isPosInDeepDark blocks mining/tunneling near shrieker while allowing safe veins');
}

// 5. Static check: 'warden' must NOT appear in skills.js HOSTILE_NAMES or combat.js ALL_HOSTILE_NAMES
{
  const src = fs.readFileSync(new URL('../src/skills.js', import.meta.url), 'utf8');
  const m = src.match(/const HOSTILE_NAMES = new Set\(\[([\s\S]*?)\]\);/);
  assert.ok(m, 'HOSTILE_NAMES must exist in skills.js');
  assert.ok(!m[1].includes("'warden'") && !m[1].includes('"warden"'), 'warden must NOT be in HOSTILE_NAMES');
  const csrc = fs.readFileSync(new URL('../src/combat.js', import.meta.url), 'utf8');
  assert.ok(csrc.includes("filter((k) => k !== 'warden')") && csrc.includes("tactic: 'evade_stealth'"), 'combat.js must exclude and evade warden');
  console.log('PASS: skills.js & combat.js never attack warden');
}

console.log('ALL_DEEP_DARK_TESTS_OK');
