// Pure Node ESM unit tests for v5.0 features: Water Bucket MLG, lava pitch fix,
// 2D tactical radar snapshot, villager trading try/finally, and boat/portal follow helpers.
import assert from 'node:assert/strict';
import { Vec3 } from 'vec3';
import { SurvivalReflex, shouldTriggerWaterMlg } from '../src/reflex.js';
import { BotStateStore } from '../src/state.js';
import { CompanionSkills, parseTradeMatches, resolveBoatPortalFollow } from '../src/skills.js';

// 1. Water Bucket MLG detection & execution (downward pitch -Math.PI/2 + Nether exclusion)
{
  const pitches = [];
  let activates = 0;
  const bot = {
    entity: { position: new Vec3(0, 74, 0), velocity: new Vec3(0, -0.72, 0), onGround: false, yaw: 0.4, effects: {}, isOnFire: false },
    game: { dimension: 'minecraft:overworld' },
    entities: {},
    health: 20,
    food: 20,
    oxygenLevel: 20,
    isSleeping: false,
    inventory: { items: () => [{ name: 'water_bucket', count: 1 }], emptySlotCount: () => 20, slots: {} },
    blockAt: (p) => (Math.round(p.y) <= 71 ? { name: 'stone', boundingBox: 'block', position: p } : { name: 'air', boundingBox: 'empty', position: p }),
    findBlock: () => null,
    equip: async () => {},
    look: async (_yaw, pitch) => { pitches.push(pitch); },
    activateItem: () => { activates += 1; },
    setControlState: () => {},
    pathfinder: { setGoal: () => {}, isMoving: () => false },
    pvp: { stop: () => {}, target: null },
  };
  assert.equal(shouldTriggerWaterMlg(bot, false).should, true, 'should trigger MLG in overworld fast fall');
  assert.equal(shouldTriggerWaterMlg(bot, true).should, false, 'MUST NOT trigger water MLG in the Nether');

  const events = [];
  const store = {
    connected: true,
    inDeepDark: false,
    config: { survivalReflexes: true },
    reflexStats: { creeperDodges: 0, lavaEscapes: 0, deepDarkAvoids: 0, mlgSaves: 0, unstucks: 0, itemsCollected: 0, lastReflex: '' },
    recordReflex(k, label) { if (k in this.reflexStats) this.reflexStats[k] += 1; this.reflexStats.lastReflex = label; },
    emitEvent(kind, text) { events.push({ kind, text }); },
    findOwnerEntity: () => null,
    getWaypoint: () => null,
  };
  const reflex = new SurvivalReflex(() => bot, store, () => null, () => null);
  assert.equal(reflex.tryWaterMlg(), true);
  await new Promise((r) => setTimeout(r, 30));
  assert.equal(store.reflexStats.mlgSaves, 1);
  assert.ok(events.some((e) => e.kind === 'mlg_save'));
  assert.ok(pitches.length >= 1 && pitches[0] === -Math.PI / 2, `MLG pitch must be -Math.PI/2 (down), got ${pitches}`);
  assert.ok(activates >= 1);
  console.log('PASS: Water Bucket MLG rescue (downward pitch -PI/2, Nether excluded)');
}

// 2. Lava escape uses corrected downward pitch (-Math.PI/2)
{
  const pitches = [];
  const bot = {
    entity: { position: new Vec3(0, 64, 0), velocity: new Vec3(0, 0, 0), onGround: true, yaw: 0, effects: {}, isOnFire: true },
    game: { dimension: 'minecraft:overworld' },
    entities: {},
    health: 20,
    food: 20,
    oxygenLevel: 20,
    isSleeping: false,
    inventory: { items: () => [{ name: 'water_bucket', count: 1 }], emptySlotCount: () => 20, slots: {} },
    blockAt: () => ({ name: 'fire', boundingBox: 'empty' }),
    findBlock: () => null,
    equip: async () => {},
    look: async (_yaw, pitch) => { pitches.push(pitch); },
    activateItem: () => {},
    setControlState: () => {},
    pathfinder: { setGoal: () => {}, isMoving: () => false },
    pvp: { stop: () => {}, target: null },
  };
  const store = {
    connected: true,
    inDeepDark: false,
    config: { survivalReflexes: true },
    reflexStats: { creeperDodges: 0, lavaEscapes: 0, deepDarkAvoids: 0, mlgSaves: 0, unstucks: 0, itemsCollected: 0, lastReflex: '' },
    recordReflex(k) { if (k in this.reflexStats) this.reflexStats[k] += 1; },
    emitEvent() {},
    findOwnerEntity: () => null,
    getWaypoint: () => null,
  };
  new SurvivalReflex(() => bot, store, () => null, () => null).tick();
  await new Promise((r) => setTimeout(r, 30));
  assert.equal(pitches[0], -Math.PI / 2, `lava water bucket pitch must be -Math.PI/2, got ${pitches[0]}`);
  console.log('PASS: Lava escape water bucket downward pitch fixed (-PI/2)');
}

// 3. 2D Tactical Radar snapshot structure
{
  const store = new BotStateStore({ owner: 'PlayerOne' });
  store.connected = true;
  store.setWaypoint('home', { x: 10, y: 64, z: -6, dimension: 'minecraft:overworld', tag: '基地' });
  store.upsertScannedChest({ x: 4, y: 64, z: 5, dimension: 'minecraft:overworld', label: '矿箱', items: [{ name: 'iron_ingot', count: 12 }] });
  const bot = {
    username: 'Xiaoyi',
    health: 20,
    food: 20,
    isRaining: false,
    game: { dimension: 'minecraft:overworld' },
    time: { timeOfDay: 1000 },
    entity: { position: new Vec3(0, 64, 0), yaw: 0.5 },
    players: { PlayerOne: { entity: { type: 'player', username: 'PlayerOne', position: new Vec3(3, 64, 2) } } },
    entities: {
      p1: { type: 'player', username: 'PlayerOne', position: new Vec3(3, 64, 2) },
      z1: { type: 'hostile', name: 'zombie', position: new Vec3(-5, 64, 4) },
      v1: { type: 'mob', name: 'villager', position: new Vec3(6, 64, -3) },
      w1: { type: 'hostile', name: 'warden', position: new Vec3(12, 64, 0) },
    },
    inventory: { slots: {} },
    heldItem: null,
  };
  const snap = store.snapshot(bot);
  assert.ok(snap.radar && snap.radar.range === 24);
  const kinds = new Set(snap.radar.entities.map((e) => e.kind));
  assert.ok(kinds.has('owner') && kinds.has('hostile') && kinds.has('villager') && kinds.has('warden'));
  const ptKinds = new Set(snap.radar.points.map((p) => p.kind));
  assert.ok(ptKinds.has('chest') && ptKinds.has('waypoint'));
  console.log('PASS: 2D Tactical Radar snapshot (entities + chests + waypoints)');
}

// 4. Villager trading parser & scanVillagers always closes trade window in finally
{
  const sampleTrades = [
    { inputItem1: { name: 'emerald', count: 18 }, inputItem2: { name: 'book', count: 1 }, outputItem: { name: 'enchanted_book', count: 1, nbt: { StoredEnchantments: [{ id: 'minecraft:mending', lvl: 1 }] } }, tradeDisabled: false },
    { inputItem1: { name: 'emerald', count: 1 }, outputItem: { name: 'bread', count: 6 }, tradeDisabled: false },
  ];
  const matched = parseTradeMatches(sampleTrades, '经验修补');
  assert.equal(matched.length, 1);
  assert.equal(matched[0].outputName, 'enchanted_book');

  // MC 26.2 numeric enchantment ID component decoding (id 23 -> mending)
  const compTrades = [
    { inputItem1: { name: 'emerald', count: 12 }, outputItem: { name: 'enchanted_book', count: 1, components: [{ type: 'stored_enchantments', data: { enchantments: [{ id: 23, level: 1 }] } }] }, tradeDisabled: false },
  ];
  const fakeReg = { enchantments: { 23: { id: 23, name: 'mending', displayName: 'Mending' } } };
  const compMatched = parseTradeMatches(compTrades, '经验修补', fakeReg);
  assert.equal(compMatched.length, 1, 'must decode numeric enchantment ID 23 -> mending on MC 26.2');

  let closed = false;
  let traded = false;
  const mockBot = {
    entity: { position: new Vec3(0, 64, 0) },
    entities: { v1: { id: 'v1', name: 'villager', position: new Vec3(2, 64, 0) } },
    openVillager: async () => ({ trades: sampleTrades, close: () => { closed = true; } }),
    trade: async (_w, idx, qty) => { if (idx === 0 && qty === 1) traded = true; },
    pathfinder: { goto: async () => {} },
  };
  const store = new BotStateStore();
  const skills = new CompanionSkills(() => mockBot, store, { triggerEmote: async () => {} });
  const scanRes = await skills.scanVillagers('经验修补');
  assert.equal(scanRes.ok, true);
  assert.equal(closed, true, 'openVillager window must be closed in finally');
  closed = false;
  const tradeRes = await skills.tradeVillager('mending', 1);
  assert.equal(tradeRes.ok, true);
  assert.equal(traded, true);
  assert.equal(closed, true, 'tradeVillager window must be closed in finally');
  console.log('PASS: Villager scan/trade + Chinese alias + try/finally window close');
}

// 5. Boat mount/dismount & Nether portal follow resolver
{
  const portalBot = {
    entity: { position: new Vec3(0, 64, 0) },
    vehicle: null,
    entities: {},
    findBlock: ({ matching }) => (matching({ name: 'nether_portal' }) ? { name: 'nether_portal', position: new Vec3(4, 64, 0) } : null),
  };
  assert.equal(resolveBoatPortalFollow(portalBot, null).action, 'enter_portal');

  const boatBot = {
    entity: { position: new Vec3(0, 64, 0) },
    vehicle: null,
    entities: { b1: { id: 'b1', name: 'oak_boat', position: new Vec3(2, 64, 0) } },
  };
  const ownerInBoat = { entity: { position: new Vec3(5, 64, 0), vehicle: { name: 'oak_boat' } } };
  assert.equal(resolveBoatPortalFollow(boatBot, ownerInBoat).action, 'mount_boat');

  boatBot.vehicle = { name: 'oak_boat' };
  const ownerOnLand = { entity: { position: new Vec3(8, 64, 0), vehicle: null } };
  assert.equal(resolveBoatPortalFollow(boatBot, ownerOnLand).action, 'dismount_boat');
  console.log('PASS: Boat mount/dismount & Nether portal follow resolver');
}

console.log('ALL_V5_FEATURES_OK');
