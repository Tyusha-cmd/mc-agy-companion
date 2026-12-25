// Pure Node ESM unit tests for v6.0 bot modules:
// storage.js, farming.js, alchemy.js, elytra.js, pov.js, Bloodhound attribution,
// BANNED_FOODS hygiene, and recover_items death recovery.
import assert from 'node:assert/strict';
import { Vec3 } from 'vec3';
import { classifyItemCategory, sortChestsSmart } from '../src/storage.js';
import { findBreedingFood, breedNearbyAnimals, resetBreedCooldowns } from '../src/farming.js';
import { POTION_RECIPES, enchantItemNearby, brewPotionNearby } from '../src/alchemy.js';
import { hasElytraReady } from '../src/elytra.js';
import { buildPovSnapshot } from '../src/pov.js';
import { CombatEngine } from '../src/combat.js';
import { BANNED_FOODS } from '../src/reflex.js';
import { BotStateStore } from '../src/state.js';
import { CompanionSkills } from '../src/skills.js';

// 1. Storage categorization & smart sort (always closes chests in try/finally)
{
  assert.equal(classifyItemCategory('minecraft:iron_ore'), 'ores');
  assert.equal(classifyItemCategory('oak_log'), 'wood');
  assert.equal(classifyItemCategory('hopper'), 'redstone');
  assert.equal(classifyItemCategory('cooked_beef'), 'food_farm');
  assert.equal(classifyItemCategory('diamond_sword'), 'gear');
  assert.equal(classifyItemCategory('gunpowder'), 'mob_loot');
  assert.equal(classifyItemCategory('cobblestone'), 'blocks');

  let closedCount = 0;
  const deposited = [];
  const inv = [
    { name: 'iron_ingot', type: 10, count: 8 },
    { name: 'oak_log', type: 11, count: 16 },
    { name: 'diamond_sword', type: 12, count: 1 }, // protected
  ];
  const mockBot = {
    game: { dimension: 'minecraft:overworld' },
    entity: { position: new Vec3(0, 64, 0) },
    registry: { blocksByName: { chest: { id: 54 }, trapped_chest: { id: 146 }, barrel: { id: 458 } } },
    findBlocks: () => [new Vec3(2, 64, 0), new Vec3(4, 64, 0)],
    blockAt: (p) => ({ name: 'chest', position: p, boundingBox: 'block' }),
    inventory: { items: () => inv },
    pathfinder: { goto: async () => {} },
    openContainer: async () => ({
      deposit: async (type, _meta, count) => {
        deposited.push({ type, count });
        const idx = inv.findIndex((x) => x.type === type);
        if (idx >= 0) inv.splice(idx, 1);
      },
      containerItems: () => [],
      close: () => { closedCount += 1; },
    }),
  };
  const store = new BotStateStore();
  const res = await sortChestsSmart(mockBot, store, { isProtectedItem: (n) => n === 'diamond_sword' });
  assert.equal(res.ok, true);
  assert.equal(res.movedTotal, 24);
  assert.equal(closedCount, 2, 'every chest window must be closed in finally');
  assert.equal(inv.length, 1, 'protected item must stay in inventory');
  console.log('PASS: storage.js categorize + smart sort + finally close');
}

// 2. Animal breeding & cooldown dedup
{
  resetBreedCooldowns();
  let activated = 0;
  const cow = { id: 'c1', name: 'cow', type: 'animal', position: new Vec3(2, 64, 0), height: 1.4 };
  const bot = {
    entity: { position: new Vec3(0, 64, 0) },
    entities: { c1: cow },
    inventory: { items: () => [{ name: 'wheat', count: 4 }] },
    blockAt: () => ({ name: 'grass_block', boundingBox: 'block' }),
    equip: async () => {},
    lookAt: async () => {},
    activateEntity: async () => { activated += 1; },
    pathfinder: { goto: async () => {} },
  };
  assert.equal(findBreedingFood(bot, 'cow').name, 'wheat');
  const res1 = await breedNearbyAnimals(bot, new BotStateStore());
  assert.equal(res1.ok, true);
  assert.equal(activated, 1);
  // Calling again immediately must respect cooldown
  const res2 = await breedNearbyAnimals(bot, new BotStateStore());
  assert.equal(res2.ok, false);
  assert.equal(activated, 1);
  console.log('PASS: farming.js breed food + activateEntity + cooldown dedup');
}

// 3. Alchemy: enchanting & brewing diagnostics + finally close
{
  assert.ok(POTION_RECIPES.fire_resistance);
  let encClosed = false;
  const encBot = {
    entity: { position: new Vec3(0, 64, 0) },
    experience: { level: 30 },
    registry: { blocksByName: { enchanting_table: { id: 116 } } },
    findBlock: (opts) => {
      const m = opts?.matching;
      if (Array.isArray(m) && m.includes(116)) return { name: 'enchanting_table', position: new Vec3(2, 64, 0) };
      if (typeof m === 'function' && m({ name: 'enchanting_table' })) return { name: 'enchanting_table', position: new Vec3(2, 64, 0) };
      return null;
    },
    inventory: { items: () => [{ name: 'lapis_lazuli', count: 6 }, { name: 'iron_sword', count: 1, enchants: [] }] },
    pathfinder: { goto: async () => {} },
    openEnchantmentTable: async () => ({
      enchantments: [{ level: 3 }, { level: 10 }, { level: 22 }],
      putTargetItem: async () => {},
      putLapis: async () => {},
      enchant: async (slot) => assert.equal(slot, 2),
      takeTargetItem: async () => ({ name: 'iron_sword' }),
      close: () => { encClosed = true; },
    }),
  };
  const eRes = await enchantItemNearby(encBot, new BotStateStore(), { tier: 2 });
  assert.equal(eRes.ok, true);
  assert.equal(encClosed, true);

  const brewBotMissing = {
    entity: { position: new Vec3(0, 64, 0) },
    registry: { blocksByName: { brewing_stand: { id: 117 } } },
    findBlock: (opts) => {
      const m = opts?.matching;
      if (Array.isArray(m) && m.includes(117)) return { name: 'brewing_stand', position: new Vec3(2, 64, 0) };
      if (typeof m === 'function' && m({ name: 'brewing_stand' })) return { name: 'brewing_stand', position: new Vec3(2, 64, 0) };
      return null;
    },
    inventory: { items: () => [{ name: 'potion', count: 1 }] },
  };
  const bMiss = await brewPotionNearby(brewBotMissing, new BotStateStore(), { potion: 'fire_resistance' });
  assert.equal(bMiss.ok, false);
  assert.ok(Array.isArray(bMiss.missing) && bMiss.missing.length >= 2);
  console.log('PASS: alchemy.js enchant + brewing missing diagnostics + finally close');
}

// 4. Elytra readiness check
{
  assert.equal(hasElytraReady({ inventory: { slots: {}, items: () => [{ name: 'elytra', count: 1 }] } }), true);
  assert.equal(hasElytraReady({ inventory: { slots: {}, items: () => [] } }), false);
  console.log('PASS: elytra.js readiness detection');
}

// 5. POV snapshot surface culling & entities
{
  const blocks = new Map();
  // Build a 3x3x3 solid cube centered at (0,64,0); center (0,64,0) MUST be culled!
  for (let x = -1; x <= 1; x++) {
    for (let y = 63; y <= 65; y++) {
      for (let z = -1; z <= 1; z++) {
        blocks.set(`${x},${y},${z}`, { name: 'stone', boundingBox: 'block' });
      }
    }
  }
  const povBot = {
    entity: { position: new Vec3(0, 64, 0), yaw: 0.2, pitch: -0.1 },
    game: { dimension: 'minecraft:overworld' },
    time: { timeOfDay: 1000 },
    health: 19,
    food: 18,
    blockAt: (p) => blocks.get(`${Math.floor(p.x)},${Math.floor(p.y)},${Math.floor(p.z)}`) || { name: 'air', boundingBox: 'empty' },
    entities: {
      p1: { type: 'player', username: 'Owner', position: new Vec3(3, 64, 1) },
      z1: { type: 'hostile', name: 'zombie', position: new Vec3(-4, 64, 2) },
    },
  };
  const pov = buildPovSnapshot(povBot, new BotStateStore({ owner: 'Owner' }), { radiusXZ: 4, radiusY: 3 });
  assert.equal(pov.ok, true);
  assert.equal(pov.blocks.length, 26, 'center enclosed block must be culled from 3x3x3 cube');
  assert.equal(pov.entities.length, 2);
  console.log('PASS: pov.js 6-face surface culling & entities');
}

// 6. Bloodhound damage attribution + BANNED_FOODS hygiene + recover_items
{
  assert.ok(BANNED_FOODS.has('rotten_flesh') && BANNED_FOODS.has('pufferfish') && BANNED_FOODS.has('spider_eye'));
  const store = new BotStateStore({ owner: 'Owner' });
  const zombie = { id: 'z9', name: 'zombie', type: 'hostile', position: new Vec3(1.5, 64, 0) };
  const owner = { id: 'o1', type: 'player', username: 'Owner', position: new Vec3(0, 64, 0) };
  const combatBot = {
    entity: { id: 'b1', position: new Vec3(0, 64, 1) },
    entities: { z9: zombie, o1: owner },
  };
  const engine = new CombatEngine(() => combatBot, store);
  engine.recordEntityHurt(owner, combatBot);
  assert.ok(engine.recentAggressors.has('z9'));
  assert.equal(store.combatStats.lastAttacker, 'zombie');

  // recover_items moves to recorded death coordinate
  store.lastDeathPos = { x: 10, y: 64, z: -4, dimension: 'minecraft:overworld', at: Date.now() };
  let moved = false;
  const rBot = {
    entity: { position: new Vec3(0, 64, 0) },
    game: { dimension: 'minecraft:overworld' },
    entities: {},
    inventory: { items: () => [], slots: {} },
    blockAt: () => ({ name: 'grass_block', boundingBox: 'block' }),
    pathfinder: { goto: async () => { moved = true; } },
  };
  const skills = new CompanionSkills(() => rBot, store, { triggerEmote: async () => {} });
  const rRes = await skills.recoverDeathItems();
  assert.equal(rRes.ok, true);
  assert.equal(moved, true);
  console.log('PASS: Bloodhound attribution + BANNED_FOODS + recover_items');
}

console.log('ALL v6 BOT FEATURE TESTS PASSED!');
