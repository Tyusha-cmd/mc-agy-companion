// Pure Node ESM unit tests for All-Mob PvE Combat Engine (v4.2)
import assert from 'node:assert/strict';
import { Vec3 } from 'vec3';
import {
  ALL_HOSTILE_NAMES,
  CombatEngine,
  MOB_TACTICS,
  getMobTactic,
  solveBallisticAim,
} from '../src/combat.js';

function makeStore() {
  const events = [];
  return {
    connected: true,
    inDeepDark: false,
    combatStyle: 'auto',
    config: { guardEnabled: true },
    events,
    reflexStats: { lastReflex: '' },
    combatStats: { kills: 0, crits: 0, bowShots: 0, fireballsDeflected: 0, totemSwaps: 0, activeTactic: '', targetName: '' },
    recordCombat(k, label = '') {
      if (k && k in this.combatStats) this.combatStats[k] += 1;
      if (label) this.reflexStats.lastReflex = label;
    },
    emitEvent(kind, text) { events.push({ kind, text }); },
    findOwnerEntity: () => null,
  };
}

function makeBot(overrides = {}) {
  const attacked = [];
  const equipped = [];
  const controlStates = {};
  let goalSet = null;
  let dugPos = null;
  let activatedOffhand = false;
  let activatedMain = false;
  const inv = overrides.inventory || [];
  return {
    attacked,
    equipped,
    controlStates,
    getGoal: () => goalSet,
    getDugPos: () => dugPos,
    didActivateMain: () => activatedMain,
    didActivateOffhand: () => activatedOffhand,
    health: overrides.health ?? 20,
    food: 20,
    isSleeping: false,
    quickBarSlot: 0,
    heldItem: inv[0] || null,
    entity: {
      position: new Vec3(0, 64, 0),
      velocity: new Vec3(0, 0, 0),
      onGround: true,
      effects: {},
      isOnFire: false,
      ...(overrides.entity || {}),
    },
    entities: overrides.entities || {},
    inventory: {
      items: () => inv,
      slots: overrides.slots || {},
    },
    blockAt: overrides.blockAt || (() => ({ name: 'air' })),
    findBlock: overrides.findBlock || (() => null),
    equip: async (item, dest) => { equipped.push({ name: item.name, dest }); },
    lookAt: async () => {},
    look: async () => {},
    attack: (ent) => { attacked.push(ent.name || ent.id); },
    activateItem: (offhand) => { if (offhand) activatedOffhand = true; else activatedMain = true; },
    deactivateItem: () => {},
    dig: async (blk) => { dugPos = blk.position; },
    setControlState: (k, v) => { controlStates[k] = v; },
    pathfinder: { setGoal: (g) => { goalSet = g; } },
  };
}

// 1. solveBallisticAim: finite yaw/pitch with upward gravity compensation & velocity lead
{
  const aimStatic = solveBallisticAim(new Vec3(0, 64, 0), new Vec3(18, 64, 0), new Vec3(0, 0, 0), 3.0);
  assert.equal(aimStatic.reachable, true);
  assert.ok(Number.isFinite(aimStatic.yaw) && Number.isFinite(aimStatic.pitch));
  assert.ok(aimStatic.pitch > 0, `gravity compensation should aim upward, got ${aimStatic.pitch}`);

  const aimMoving = solveBallisticAim(new Vec3(0, 64, 0), new Vec3(18, 64, 0), new Vec3(0, 0, 0.25), 3.0);
  assert.notEqual(aimMoving.yaw, aimStatic.yaw, 'moving target must shift yaw for lead prediction');
  console.log('PASS: solveBallisticAim (upward arc + velocity lead)');
}

// 2. getMobTactic covers ALL key mob categories (38+ mobs, Warden never in ALL_HOSTILE_NAMES)
{
  assert.ok(Object.keys(MOB_TACTICS).length >= 35, `expected >=35 mob tactics, got ${Object.keys(MOB_TACTICS).length}`);
  assert.ok(!ALL_HOSTILE_NAMES.has('warden'), 'warden must NEVER be in ALL_HOSTILE_NAMES');
  const checks = [
    ['warden', 'evade_stealth', false],
    ['creaking', 'destroy_creaking_heart', false],
    ['breeze', 'melee_only_breeze', false],
    ['creeper', 'creeper_kite', true],
    ['ghast', 'fireball_deflect_bow', true],
    ['blaze', 'blaze_fire_shield', true],
    ['skeleton', 'ranged_strafe_shield', true],
    ['enderman', 'enderman_safe', false],
    ['witch', 'burst_rush_milk', true],
    ['evoker', 'priority_interrupt', true],
    ['vindicator', 'heavy_kite', true],
    ['ravager', 'ravager_bow_kite', true],
    ['shulker', 'shulker_deflect_rush', true],
    ['guardian', 'guardian_beam_rush', false],
    ['phantom', 'anti_air_bow_shield', true],
    ['cave_spider', 'spider_kite', true],
    ['wither_skeleton', 'wither_kite_milk', true],
    ['hoglin', 'knockback_kite', true],
    ['zombie', 'standard_crit', true],
    ['ender_dragon', 'boss_assist', true],
  ];
  for (const [name, expTactic, expBow] of checks) {
    const t = getMobTactic(name);
    assert.equal(t.tactic, expTactic, `${name} tactic mismatch`);
    assert.equal(t.bowAllowed, expBow, `${name} bowAllowed mismatch`);
  }
  console.log(`PASS: getMobTactic (${Object.keys(MOB_TACTICS).length} mobs mapped, Warden stealth-only)`);
}

// 3. Breeze is arrow-immune -> NEVER fires bow even with bow+arrows
{
  const store = makeStore();
  const bot = makeBot({
    inventory: [{ name: 'bow', count: 1 }, { name: 'arrow', count: 32 }, { name: 'diamond_sword', count: 1 }],
    entities: { b1: { id: 'b1', name: 'breeze', position: new Vec3(6, 64, 0) } },
  });
  const eng = new CombatEngine(() => bot, store);
  assert.equal(eng.tick(), true);
  assert.equal(store.combatStats.bowShots, 0, 'Breeze must NEVER trigger bow shot');
  assert.equal(store.combatStats.activeTactic, 'melee_only_breeze');
  console.log('PASS: Breeze never fires bow (melee_only_breeze)');
}

// 4. Ghast fireball deflect + Shulker bullet deflect
{
  const store = makeStore();
  const bot = makeBot({
    entities: { fb1: { id: 'fb1', name: 'fireball', position: new Vec3(3.2, 65, 0) } },
  });
  const eng = new CombatEngine(() => bot, store);
  assert.equal(eng.tick(), true);
  assert.equal(store.combatStats.fireballsDeflected, 1);
  assert.ok(bot.attacked.includes('fireball'));

  const bot2 = makeBot({
    entities: { sb1: { id: 'sb1', name: 'shulker_bullet', position: new Vec3(2.8, 65, 0) } },
  });
  const eng2 = new CombatEngine(() => bot2, store);
  assert.equal(eng2.tick(), true);
  assert.equal(store.combatStats.fireballsDeflected, 2);
  console.log('PASS: Ghast fireball & Shulker bullet auto-deflect');
}

// 5. Auto-Totem swap when hp <= 9
{
  const store = makeStore();
  const bot = makeBot({
    health: 8,
    inventory: [{ name: 'totem_of_undying', count: 1 }],
  });
  const eng = new CombatEngine(() => bot, store);
  eng.tick();
  assert.equal(store.combatStats.totemSwaps, 1);
  assert.equal(bot.equipped[0]?.name, 'totem_of_undying');
  assert.equal(bot.equipped[0]?.dest, 'off-hand');
  console.log('PASS: Auto-Totem swaps to off-hand at HP <= 9');
}

// 6. Creaking breaks creaking_heart block instead of hitting immune mob
{
  const store = makeStore();
  const heartPos = new Vec3(2, 64, 0);
  const bot = makeBot({
    inventory: [{ name: 'iron_axe', count: 1 }],
    entities: { c1: { id: 'c1', name: 'creaking', position: new Vec3(4, 64, 0) } },
    findBlock: ({ matching }) => {
      const b = { name: 'creaking_heart', position: heartPos };
      return matching(b) ? b : null;
    },
    blockAt: (p) => (p.equals(heartPos) ? { name: 'creaking_heart', position: heartPos } : { name: 'air' }),
  });
  const eng = new CombatEngine(() => bot, store);
  assert.equal(eng.tick(), true);
  assert.deepEqual(bot.getDugPos(), heartPos);
  assert.equal(bot.attacked.length, 0, 'must NOT waste melee swings on immune Creaking');
  console.log('PASS: Creaking breaks creaking_heart block');
}

// 7. Warden is never attacked + >=3 mobs trigger anti-surround kiting
{
  const store = makeStore();
  const wardenBot = makeBot({
    entities: { w1: { id: 'w1', name: 'warden', position: new Vec3(3, 64, 0) } },
  });
  assert.equal(new CombatEngine(() => wardenBot, store).tick(), false);
  assert.equal(wardenBot.attacked.length, 0);

  const crowdBot = makeBot({
    entities: {
      z1: { id: 'z1', name: 'zombie', position: new Vec3(2.5, 64, 0) },
      z2: { id: 'z2', name: 'zombie', position: new Vec3(2.8, 64, 1) },
      z3: { id: 'z3', name: 'zombie', position: new Vec3(3.0, 64, -1) },
    },
  });
  assert.equal(new CombatEngine(() => crowdBot, store).tick(), true);
  const g = crowdBot.getGoal();
  assert.ok(g && g.x < 0, `expected backward kite goal away from +X zombie crowd, got ${JSON.stringify(g)}`);
  console.log('PASS: Warden never attacked & >=3 crowd anti-surround kiting');
}

console.log('ALL_COMBAT_TESTS_OK');
