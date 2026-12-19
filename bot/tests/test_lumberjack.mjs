// Pure Node ESM unit tests for bot/src/lumberjack.js (v4.1)
import assert from 'node:assert/strict';
import { Vec3 } from 'vec3';
import {
  LumberjackController,
  classifyTree,
  compute2x2SpiralPlan,
  computeTall1x1Plan,
  isNaturalTreeCluster,
} from '../src/lumberjack.js';

function key(x, y, z) {
  return `${Math.floor(x)},${Math.floor(y)},${Math.floor(z)}`;
}

function makeWorld() {
  const blocks = new Map();
  return {
    blocks,
    set(x, y, z, name, props = {}) {
      blocks.set(key(x, y, z), {
        name,
        position: new Vec3(x, y, z),
        getProperties: () => props,
      });
    },
    get(p) {
      const k = key(p.x, p.y, p.z);
      return blocks.get(k) || { name: 'air', position: new Vec3(p.x, p.y, p.z), getProperties: () => ({}) };
    },
  };
}

// 1. classifyTree: normal 1x1, tall branching 1x1, giant 2x2 mega spruce
{
  const normalOak = [0, 1, 2, 3, 4].map((y) => ({ x: 0, y, z: 0, name: 'oak_log' }));
  const c1 = classifyTree(normalOak);
  assert.equal(c1.kind, 'normal');
  assert.equal(c1.height, 5);
  assert.equal(c1.is2x2, false);
  assert.equal(c1.saplingName, 'oak_sapling');

  const tallOak = [
    ...[0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((y) => ({ x: 2, y, z: 3, name: 'oak_log' })),
    { x: 3, y: 8, z: 3, name: 'oak_log' },
    { x: 4, y: 9, z: 4, name: 'oak_log' },
  ];
  const c2 = classifyTree(tallOak);
  assert.equal(c2.kind, 'tall_1x1');
  assert.equal(c2.height, 11);
  assert.equal(c2.is2x2, false);

  const megaSpruce = [];
  for (let y = 0; y < 18; y++) {
    for (const [dx, dz] of [[0, 0], [1, 0], [0, 1], [1, 1]]) {
      megaSpruce.push({ x: 10 + dx, y, z: 20 + dz, name: 'spruce_log' });
    }
  }
  const c3 = classifyTree(megaSpruce);
  assert.equal(c3.kind, 'tall_2x2');
  assert.equal(c3.height, 18);
  assert.equal(c3.is2x2, true);
  assert.equal(c3.baseSpots.length, 4);
  assert.equal(c3.saplingName, 'spruce_sapling');
  assert.equal(c3.requires2x2Saplings, false);

  const darkOak = [];
  for (let y = 0; y < 7; y++) {
    for (const [dx, dz] of [[0, 0], [1, 0], [0, 1], [1, 1]]) {
      darkOak.push({ x: -5 + dx, y, z: 5 + dz, name: 'dark_oak_log' });
    }
  }
  const c4 = classifyTree(darkOak);
  assert.equal(c4.kind, 'tall_2x2');
  assert.equal(c4.requires2x2Saplings, true);
  console.log('PASS: classifyTree (normal / tall_1x1 / mega_spruce / dark_oak)');
}

// 2. isNaturalTreeCluster: accepts real tree, rejects player cabin
{
  const w = makeWorld();
  const realLogs = [];
  for (let y = 64; y <= 68; y++) {
    w.set(0, y, 0, 'oak_log');
    realLogs.push({ x: 0, y, z: 0, name: 'oak_log' });
  }
  w.set(1, 67, 0, 'oak_leaves', { persistent: false });
  w.set(-1, 67, 0, 'oak_leaves', { persistent: false });
  w.set(0, 69, 0, 'oak_leaves', { persistent: false });
  assert.equal(isNaturalTreeCluster(realLogs, (v) => w.get(v)), true);

  // Player cabin pillar touching planks, torch, cobblestone, bed
  const hw = makeWorld();
  const cabinLogs = [];
  for (let y = 64; y <= 67; y++) {
    hw.set(10, y, 10, 'oak_log');
    cabinLogs.push({ x: 10, y, z: 10, name: 'oak_log' });
  }
  hw.set(11, 64, 10, 'oak_planks');
  hw.set(10, 64, 11, 'cobblestone');
  hw.set(11, 66, 10, 'wall_torch');
  hw.set(10, 68, 10, 'oak_leaves', { persistent: true });
  hw.set(11, 68, 10, 'oak_leaves', { persistent: true });
  assert.equal(isNaturalTreeCluster(cabinLogs, (v) => hw.get(v)), false);
  console.log('PASS: isNaturalTreeCluster (accepts forest tree, rejects player cabin)');
}

// 3. compute2x2SpiralPlan: full coverage, |dy| <= 1 steps, top-down clear
{
  const mega = [];
  for (let y = 64; y < 78; y++) {
    for (const [dx, dz] of [[0, 0], [1, 0], [0, 1], [1, 1]]) {
      mega.push({ x: 4 + dx, y, z: 4 + dz, name: 'spruce_log' });
    }
  }
  const cluster = classifyTree(mega);
  const plan = compute2x2SpiralPlan(cluster);
  for (let i = 1; i < plan.ascentSteps.length; i++) {
    const dy = Math.abs(plan.ascentSteps[i].standPos.y - plan.ascentSteps[i - 1].standPos.y);
    assert.ok(dy <= 1, `spiral step dy=${dy} exceeds 1`);
  }
  for (let i = 1; i < plan.topDownLogs.length; i++) {
    assert.ok(plan.topDownLogs[i].y <= plan.topDownLogs[i - 1].y, 'top-down clear must be descending Y');
  }
  const covered = new Set(plan.allOrdered.map((b) => key(b.x, b.y, b.z)));
  assert.equal(covered.size, mega.length, 'spiral + topDown must cover every log in 2x2x14 tree');
  console.log('PASS: compute2x2SpiralPlan (56/56 logs covered, |dy|<=1, top-down clear)');
}

// 4. computeTall1x1Plan: crown top-down + exact reverse scaffold teardown
{
  const tall = [
    ...[64, 65, 66, 67, 68, 69, 70, 71, 72, 73].map((y) => ({ x: 0, y, z: 0, name: 'oak_log' })),
    { x: 1, y: 71, z: 0, name: 'oak_log' },
    { x: 2, y: 72, z: 1, name: 'oak_log' },
  ];
  const cluster = classifyTree(tall);
  const plan = computeTall1x1Plan(cluster);
  assert.equal(plan.topDownLogs[0].y, 73);
  assert.equal(plan.teardownCoords.length, plan.scaffoldCoords.length);
  assert.deepEqual([...plan.teardownCoords].reverse(), plan.scaffoldCoords);
  console.log('PASS: computeTall1x1Plan (top-down branches + exact reverse teardown)');
}

// 5. Mock-bot end-to-end batch FIFO test: chop tree #1 & #2 FIRST, then revisit #1 -> #2 to pick up & replant!
{
  const w = makeWorld();
  // Ground
  for (let x = -5; x <= 20; x++) {
    for (let z = -5; z <= 10; z++) {
      w.set(x, 63, z, 'grass_block');
    }
  }
  // Tree #1 at (0, 64, 0) - 1x1 oak
  for (let y = 64; y <= 68; y++) w.set(0, y, 0, 'oak_log');
  w.set(1, 67, 0, 'oak_leaves', { persistent: false });
  w.set(-1, 67, 0, 'oak_leaves', { persistent: false });
  w.set(0, 69, 0, 'oak_leaves', { persistent: false });

  // Tree #2 at (10, 64, 0) - 2x2 dark oak (tests 2x2 spiral + 4-sapling planting)
  for (let y = 64; y <= 69; y++) {
    for (const [dx, dz] of [[0, 0], [1, 0], [0, 1], [1, 1]]) {
      w.set(10 + dx, y, dz, 'dark_oak_log');
    }
  }
  w.set(12, 68, 0, 'dark_oak_leaves', { persistent: false });
  w.set(9, 68, 0, 'dark_oak_leaves', { persistent: false });
  w.set(10, 70, 0, 'dark_oak_leaves', { persistent: false });

  const actionLog = [];
  const inventoryItems = [
    { name: 'oak_sapling', count: 1 },
    { name: 'dark_oak_sapling', count: 4 },
    { name: 'dirt', count: 16 },
  ];

  const bot = {
    entity: { position: new Vec3(0, 64, 3) },
    game: { dimension: 'minecraft:overworld' },
    registry: { blocksByName: { oak_log: { id: 1 }, dark_oak_log: { id: 2 } } },
    entities: {},
    inventory: {
      items: () => inventoryItems.filter((it) => it.count > 0),
    },
    blockAt: (p) => w.get(p),
    findBlocks: ({ matching, maxDistance }) => {
      const want = new Set(matching);
      const out = [];
      for (const b of w.blocks.values()) {
        const id = b.name === 'oak_log' ? 1 : b.name === 'dark_oak_log' ? 2 : 0;
        if (want.has(id) && bot.entity.position.distanceTo(b.position) <= maxDistance) {
          out.push(b.position.clone());
        }
      }
      return out;
    },
    findBlock: () => null,
    pathfinder: {
      goto: async (goal) => {
        bot.entity.position = new Vec3(goal.x, goal.y, goal.z);
      },
    },
    equip: async () => {},
    dig: async (block) => {
      actionLog.push(`dig:${block.name}@${block.position.x},${block.position.y},${block.position.z}`);
      w.set(block.position.x, block.position.y, block.position.z, 'air');
    },
    placeBlock: async (ref, face) => {
      const tx = ref.position.x + face.x;
      const ty = ref.position.y + face.y;
      const tz = ref.position.z + face.z;
      const sap = inventoryItems.find((it) => it.name.endsWith('_sapling') && it.count > 0);
      if (sap) {
        sap.count -= 1;
        w.set(tx, ty, tz, sap.name);
        actionLog.push(`plant:${sap.name}@${tx},${ty},${tz}`);
      }
    },
    setControlState: () => {},
  };

  const store = {
    tasks: [],
    planSteps: [],
    setTask(name, detail, steps) { this.tasks.push({ name, detail, steps }); },
    getWaypoint() { return null; },
    emitEvent() {},
  };

  const ctrl = new LumberjackController(() => bot, store, () => false);
  const res = await ctrl.runForestHarvest({ trees: 2, seekForest: false, leafWaitMs: 0, secondPassWaitMs: 0 });
  assert.equal(res.ok, true);
  assert.equal(res.treesFelled, 2);
  assert.equal(res.replanted, 5); // 1 oak + 4 dark oak!
  assert.deepEqual(res.revisitOrder, ['0,64,0', '10,64,0']);

  // Verify FIFO batch order: ALL digs of tree #2 happened BEFORE the first sapling plant!
  const lastDigIdx = actionLog.findLastIndex((x) => x.startsWith('dig:'));
  const firstPlantIdx = actionLog.findIndex((x) => x.startsWith('plant:'));
  assert.ok(lastDigIdx < firstPlantIdx, `expected all digs before replants (lastDig=${lastDigIdx}, firstPlant=${firstPlantIdx})`);
  console.log('PASS: batch FIFO round-robin (chop tree#1 & #2 -> revisit #1 & #2 -> plant 1x1 + 2x2)');
}

// 6. v4.1.1: Rolling 3-tree revisit + 13m canopy vacuum + second-pass delayed sapling & 2x2 shortage fill
{
  const w = makeWorld();
  for (let x = -15; x <= 45; x++) {
    for (let z = -15; z <= 15; z++) {
      w.set(x, 63, z, 'grass_block');
    }
  }
  // 4 spaced 1x1 oak trees (x=0, 10, 20, 32)
  const xs = [0, 10, 20, 32];
  for (const x of xs) {
    for (let y = 64; y <= 67; y++) w.set(x, y, 0, 'oak_log');
    w.set(x + 1, 66, 0, 'oak_leaves', { persistent: false });
    w.set(x - 1, 66, 0, 'oak_leaves', { persistent: false });
    w.set(x, 68, 0, 'oak_leaves', { persistent: false });
  }
  // Delayed sapling drop sitting 12m from tree #1 (outside old 9m radius, inside new 13m vacuum!)
  const farDrop = {
    id: 'far_sap',
    name: 'item',
    type: 'object',
    objectType: 'Item',
    position: new Vec3(0, 64, 12),
    getDroppedItem: () => ({ name: 'oak_sapling' }),
  };

  const log = [];
  const inv = [{ name: 'oak_sapling', count: 3 }, { name: 'dirt', count: 8 }];
  const bot = {
    entity: { position: new Vec3(0, 64, 2) },
    game: { dimension: 'minecraft:overworld' },
    registry: { blocksByName: { oak_log: { id: 1 } } },
    entities: { far_sap: farDrop },
    inventory: { items: () => inv.filter((it) => it.count > 0) },
    blockAt: (p) => w.get(p),
    findBlocks: ({ matching, maxDistance }) => {
      const want = new Set(matching);
      const out = [];
      for (const b of w.blocks.values()) {
        if (b.name === 'oak_log' && want.has(1) && bot.entity.position.distanceTo(b.position) <= maxDistance) {
          out.push(b.position.clone());
        }
      }
      return out;
    },
    findBlock: () => null,
    pathfinder: {
      goto: async (goal) => {
        bot.entity.position = new Vec3(goal.x, goal.y, goal.z);
        // Simulate picking up far_sap when within 1.5m (tests 13m vacuum!)
        if (bot.entities.far_sap && bot.entity.position.distanceTo(farDrop.position) <= 1.5) {
          delete bot.entities.far_sap;
          inv[0].count += 1; // now enough for the 4th tree on second pass!
          log.push('pickup:far_sap@12m');
        }
      },
    },
    equip: async () => {},
    dig: async (b) => {
      log.push(`dig:${b.position.x},${b.position.y},${b.position.z}`);
      w.set(b.position.x, b.position.y, b.position.z, 'air');
    },
    placeBlock: async (ref, face) => {
      const tx = ref.position.x + face.x;
      const ty = ref.position.y + face.y;
      const tz = ref.position.z + face.z;
      if (inv[0].count > 0) {
        inv[0].count -= 1;
        w.set(tx, ty, tz, 'oak_sapling');
        log.push(`plant:${tx},${ty},${tz}`);
      }
    },
    setControlState: () => {},
  };

  const store = {
    setTask() {},
    getWaypoint() { return null; },
    emitEvent() {},
  };

  const ctrl = new LumberjackController(() => bot, store, () => false);
  const res = await ctrl.runForestHarvest({
    trees: 4,
    revisitEvery: 3,
    pickupRadius: 13,
    seekForest: false,
    leafWaitMs: 0,
    secondPassWaitMs: 0,
  });

  assert.equal(res.treesFelled, 4);
  assert.equal(res.rollingSweeps, 2); // batch 1 (trees 1..3) + batch 2 (tree 4)
  assert.equal(res.replanted, 4); // 4th tree got sapling picked up from 12m!
  assert.ok(log.includes('pickup:far_sap@12m'), 'must pick up sapling at 12m within 13m vacuum');

  // Verify rolling window: tree #1 was replanted BEFORE tree #4 (x=32) was even dug!
  const firstPlantIdx = log.findIndex((e) => e === 'plant:0,64,0');
  const tree4DigIdx = log.findIndex((e) => e.startsWith('dig:32,'));
  assert.ok(firstPlantIdx !== -1 && tree4DigIdx !== -1 && firstPlantIdx < tree4DigIdx, 'rolling revisit must happen after tree #3 before felling tree #4');
  console.log('PASS: v4.1.1 rolling 3-tree revisit + 13m canopy vacuum + second-pass cleanup');
}

console.log('ALL_LUMBERJACK_TESTS_OK');
