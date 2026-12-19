// Pure-JS multi-step recursive crafting, smart smelting, and shared chest scanner (always try/finally close).

import pkgPathfinder from 'mineflayer-pathfinder';
import { Vec3 } from 'vec3';
import { stripNs } from './state.js';

const { goals } = pkgPathfinder;

const CONTAINER_NAMES = new Set(['chest', 'trapped_chest', 'barrel']);

const FUEL_PRIORITY = [
  'coal',
  'charcoal',
  'blaze_rod',
  'coal_block', // only if smelting >= 8
  'oak_planks',
  'spruce_planks',
  'birch_planks',
  'jungle_planks',
  'acacia_planks',
  'dark_oak_planks',
  'cherry_planks',
  'pale_oak_planks',
  'stick',
];

const ORE_SMELT_INPUTS = {
  iron_ingot: 'raw_iron',
  gold_ingot: 'raw_gold',
  copper_ingot: 'raw_copper',
  glass: 'sand',
  stone: 'cobblestone',
  smooth_stone: 'stone',
  cooked_beef: 'beef',
  cooked_porkchop: 'porkchop',
  cooked_chicken: 'chicken',
  cooked_mutton: 'mutton',
  baked_potato: 'potato',
};

const FOOD_RESULTS = new Set(['cooked_beef', 'cooked_porkchop', 'cooked_chicken', 'cooked_mutton', 'baked_potato', 'cooked_salmon', 'cooked_cod']);
const ORE_RESULTS = new Set(['iron_ingot', 'gold_ingot', 'copper_ingot', 'netherite_scrap']);

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

function getContainerItemsSummary(container) {
  try {
    return container.containerItems().map((it) => ({
      name: stripNs(it.name),
      count: Number(it.count || 0),
    }));
  } catch {
    return [];
  }
}

export function detectPairCoords(bot, chestBlock) {
  if (!bot || !chestBlock || (chestBlock.name !== 'chest' && chestBlock.name !== 'trapped_chest')) {
    return { pairX: null, pairZ: null };
  }
  const props = chestBlock.getProperties?.() || {};
  if (!props.type || props.type === 'single') return { pairX: null, pairZ: null };
  const offsets = [
    new Vec3(1, 0, 0),
    new Vec3(-1, 0, 0),
    new Vec3(0, 0, 1),
    new Vec3(0, 0, -1),
  ];
  for (const off of offsets) {
    const nb = bot.blockAt(chestBlock.position.plus(off));
    if (nb && nb.name === chestBlock.name) {
      const nProps = nb.getProperties?.() || {};
      if (nProps.facing === props.facing && nProps.type && nProps.type !== 'single' && nProps.type !== props.type) {
        return { pairX: nb.position.x, pairZ: nb.position.z };
      }
    }
  }
  return { pairX: null, pairZ: null };
}

export async function recordChestContents(bot, store, chestBlock, container) {
  if (!bot || !store || !chestBlock || !container) return;
  const { pairX, pairZ } = detectPairCoords(bot, chestBlock);
  store.upsertScannedChest({
    x: chestBlock.position.x,
    y: chestBlock.position.y,
    z: chestBlock.position.z,
    pairX,
    pairZ,
    dimension: String(bot.game?.dimension || 'minecraft:overworld'),
    kind: chestBlock.name,
    items: getContainerItemsSummary(container),
  });
}

export async function scanNearbyChests(bot, store, maxDist = 16, { maxCount = 12, isCancelled = () => false } = {}) {
  const dist = Math.max(4, Math.min(24, Number.isFinite(Number(maxDist)) ? Number(maxDist) : 16));
  const ids = Array.from(CONTAINER_NAMES)
    .map((n) => bot.registry.blocksByName[n]?.id)
    .filter((id) => typeof id === 'number');
  if (!ids.length) return { ok: false, error: '未找到容器方块定义' };

  const positions = bot.findBlocks({ matching: ids, maxDistance: dist, count: maxCount }) || [];
  let scanned = 0;
  const visitedKeys = new Set();

  for (const p of positions) {
    if (isCancelled()) break;
    const block = bot.blockAt(p);
    if (!block) continue;
    const { pairX, pairZ } = detectPairCoords(bot, block);
    const key = pairX !== null ? `${Math.min(p.x, pairX)},${p.y},${Math.min(p.z, pairZ)}` : `${p.x},${p.y},${p.z}`;
    if (visitedKeys.has(key)) continue;
    visitedKeys.add(key);

    let chest = null;
    try {
      if (bot.entity.position.distanceTo(p) > 4.0) {
        await bot.pathfinder.goto(new goals.GoalNear(p.x, p.y, p.z, 2.5));
      }
      if (isCancelled()) break;
      chest = await bot.openContainer(block);
      await recordChestContents(bot, store, block, chest);
      scanned += 1;
    } catch {
      // skip unreachable container
    } finally {
      if (chest) {
        try { chest.close(); } catch {}
      }
    }
  }

  return {
    ok: true,
    scanned,
    chestsCount: store.scannedChests.length,
    message: `已扫描附近 ${scanned} 处箱子/木桶`,
  };
}

export async function withdrawFromIndexedOrNearby(bot, store, itemName, count = 1, maxDist = 16) {
  const target = stripNs(itemName);
  const want = Math.max(1, Math.min(64, Math.floor(Number(count || 1))));
  const itemDef = bot.registry.itemsByName[target];
  if (!itemDef) return 0;
  let pulledTotal = 0;

  // 1. Index-first lookup
  const indexed = store.findChestsWithItem(target, bot.game?.dimension);
  const triedKeys = new Set();
  indexed.sort((a, b) => {
    const da = bot.entity.position.distanceTo(new Vec3(a.chest.x, a.chest.y, a.chest.z));
    const db = bot.entity.position.distanceTo(new Vec3(b.chest.x, b.chest.y, b.chest.z));
    return da - db;
  });

  const tryOpenPos = async (pos) => {
    const block = bot.blockAt(pos);
    if (!block || !CONTAINER_NAMES.has(block.name)) return 0;
    let chest = null;
    try {
      if (bot.entity.position.distanceTo(pos) > 4.0) {
        await bot.pathfinder.goto(new goals.GoalNear(pos.x, pos.y, pos.z, 2.5));
      }
      chest = await bot.openContainer(block);
      const match = chest.containerItems().find((it) => it.type === itemDef.id);
      let taken = 0;
      if (match) {
        taken = Math.min(want - pulledTotal, match.count);
        await chest.withdraw(match.type, null, taken);
      }
      await recordChestContents(bot, store, block, chest);
      return taken;
    } catch {
      return 0;
    } finally {
      if (chest) {
        try { chest.close(); } catch {}
      }
    }
  };

  for (const hit of indexed) {
    if (pulledTotal >= want) break;
    const p = new Vec3(hit.chest.x, hit.chest.y, hit.chest.z);
    if (bot.entity.position.distanceTo(p) > maxDist + 8) continue;
    triedKeys.add(`${p.x},${p.y},${p.z}`);
    pulledTotal += await tryOpenPos(p);
  }

  // 2. Fallback scan nearby chests
  if (pulledTotal < want) {
    const ids = Array.from(CONTAINER_NAMES)
      .map((n) => bot.registry.blocksByName[n]?.id)
      .filter((id) => typeof id === 'number');
    const positions = bot.findBlocks({ matching: ids, maxDistance: maxDist, count: 12 }) || [];
    for (const p of positions) {
      if (pulledTotal >= want) break;
      const pk = `${p.x},${p.y},${p.z}`;
      if (triedKeys.has(pk)) continue;
      triedKeys.add(pk);
      pulledTotal += await tryOpenPos(p);
    }
  }
  return pulledTotal;
}

async function findOrPlaceWorkstation(bot, blockName, { allowPlace = true } = {}) {
  let block = bot.findBlock({
    matching: (b) => b && b.name === blockName,
    maxDistance: 12,
  });
  let placedPos = null;
  if (!block && allowPlace) {
    const item = bot.inventory.items().find((it) => it.name === blockName);
    if (item) {
      const ground = bot.findBlock({
        matching: (b) => {
          if (!b || b.boundingBox !== 'block') return false;
          const above = bot.blockAt(b.position.offset(0, 1, 0));
          return above && above.name === 'air' && b.position.distanceTo(bot.entity.position) > 1.3;
        },
        maxDistance: 4,
      });
      if (ground) {
        try {
          await bot.equip(item, 'hand');
          await bot.placeBlock(ground, new Vec3(0, 1, 0));
          placedPos = ground.position.offset(0, 1, 0);
          block = bot.blockAt(placedPos);
        } catch {}
      }
    }
  }
  if (block && bot.entity.position.distanceTo(block.position) > 3.8) {
    try {
      await bot.pathfinder.goto(new goals.GoalNear(block.position.x, block.position.y, block.position.z, 2.2));
    } catch {}
  }
  return { block, placedPos };
}

async function reclaimPlacedWorkstation(bot, placedPos) {
  if (!placedPos || !bot) return;
  try {
    const blk = bot.blockAt(placedPos);
    if (blk && (blk.name === 'crafting_table' || blk.name === 'furnace')) {
      await bot.dig(blk);
    }
  } catch {}
}

function chooseSafeFuel(bot, smeltCount) {
  const items = bot.inventory.items() || [];
  for (const fname of FUEL_PRIORITY) {
    if (fname === 'coal_block' && smeltCount < 8) continue;
    const found = items.find((it) => it.name === fname);
    if (found) return found;
  }
  return null;
}

export async function smeltItem(bot, itemName, count = 1, store, { isCancelled = () => false } = {}) {
  const target = stripNs(itemName);
  const qty = Math.max(1, Math.min(32, Math.floor(Number(count || 1))));
  const inputName = ORE_SMELT_INPUTS[target] || target;
  const inputItem = bot.inventory.items().find((it) => it.name === inputName);
  if (!inputItem) {
    return { ok: false, error: `背包里没有可烧炼原料 ${inputName}` };
  }
  const fuelItem = chooseSafeFuel(bot, qty);
  if (!fuelItem) {
    return { ok: false, error: '背包里没有安全燃料（煤炭/木炭/木板）' };
  }

  // Prefer specialized furnace types
  const prefOrder = FOOD_RESULTS.has(target)
    ? ['smoker', 'furnace']
    : ORE_RESULTS.has(target)
      ? ['blast_furnace', 'furnace']
      : ['furnace', 'blast_furnace', 'smoker'];

  let fBlock = null;
  let placedPos = null;
  for (const fn of prefOrder) {
    fBlock = bot.findBlock({ matching: (b) => b && b.name === fn, maxDistance: 16 });
    if (fBlock) break;
  }
  if (!fBlock) {
    const res = await findOrPlaceWorkstation(bot, 'furnace', { allowPlace: true });
    fBlock = res.block;
    placedPos = res.placedPos;
  }
  if (!fBlock) {
    return { ok: false, error: '附近 16 格没有熔炉，背包也没有备用熔炉' };
  }

  let furnace = null;
  try {
    if (bot.entity.position.distanceTo(fBlock.position) > 3.8) {
      await bot.pathfinder.goto(new goals.GoalNear(fBlock.position.x, fBlock.position.y, fBlock.position.z, 2.2));
    }
    furnace = await bot.openFurnace(fBlock);
    const toSmelt = Math.min(qty, inputItem.count);
    const fuelNeeded = Math.max(1, Math.ceil(toSmelt / (fuelItem.name === 'coal' || fuelItem.name === 'charcoal' ? 8 : 1.5)));
    await furnace.putFuel(fuelItem.type, null, Math.min(fuelNeeded, fuelItem.count));
    await furnace.putInput(inputItem.type, null, toSmelt);

    // Wait up to ~12s per item (capped at 90s)
    const maxWait = Math.min(90000, Math.max(12000, toSmelt * 11500));
    const start = Date.now();
    let collected = 0;
    while (Date.now() - start < maxWait && collected < toSmelt) {
      if (isCancelled()) break;
      await sleep(1500);
      const out = furnace.outputItem?.();
      if (out && out.count > 0) {
        collected += out.count;
        await furnace.takeOutput();
      }
      if (!furnace.inputItem?.() && (!furnace.outputItem?.() || furnace.outputItem().count === 0)) {
        break;
      }
    }
    return { ok: true, smelted: collected, message: `已完成烧炼，取出 ${collected} 个成品` };
  } catch (err) {
    return { ok: false, error: `烧炼失败: ${err.message}` };
  } finally {
    if (furnace) {
      try { furnace.close(); } catch {}
    }
    if (placedPos) {
      await reclaimPlacedWorkstation(bot, placedPos);
    }
  }
}

export async function recursiveCraft(bot, steps = [], store, { isCancelled = () => false } = {}) {
  if (!Array.isArray(steps) || !steps.length) {
    return { ok: false, error: '合成步骤为空' };
  }
  let tableBlock = null;
  let placedTablePos = null;
  let craftedAny = 0;

  try {
    for (const step of steps) {
      if (isCancelled()) {
        return { ok: false, error: '合成已取消' };
      }
      const kind = String(step?.kind || 'craft').toLowerCase();
      const itemName = stripNs(step?.item || '');
      const count = Math.max(1, Math.min(64, Math.floor(Number(step?.count || 1))));

      if (kind === 'withdraw') {
        await withdrawFromIndexedOrNearby(bot, store, itemName, count);
      } else if (kind === 'place_table') {
        const res = await findOrPlaceWorkstation(bot, 'crafting_table', { allowPlace: true });
        tableBlock = res.block;
        placedTablePos = res.placedPos;
      } else if (kind === 'place_furnace') {
        // smeltItem finds/places furnace as needed
      } else if (kind === 'smelt') {
        const sr = await smeltItem(bot, itemName, count, store, { isCancelled });
        if (!sr.ok) return sr;
      } else if (kind === 'craft') {
        const itemDef = bot.registry.itemsByName[itemName];
        if (!itemDef) return { ok: false, error: `未识别物品: ${itemName}` };
        const needsTable = Boolean(step?.needs_table);
        let useTable = null;
        if (needsTable) {
          if (!tableBlock) {
            const res = await findOrPlaceWorkstation(bot, 'crafting_table', { allowPlace: true });
            tableBlock = res.block;
            placedTablePos = res.placedPos;
          }
          useTable = tableBlock;
          if (!useTable) return { ok: false, error: `合成 ${itemName} 需要工作台` };
        }
        const craftTimes = Math.max(1, Math.min(32, Math.floor(Number(step?.craft_times || 1))));
        const recipes = bot.recipesFor(itemDef.id, null, 1, useTable);
        if (!recipes.length) {
          return { ok: false, error: `材料不足或缺少工作台，无法合成 ${itemName}` };
        }
        await bot.craft(recipes[0], craftTimes, useTable);
        craftedAny += count;
      }
    }
    return { ok: true, message: `递归合成完成（共产出 ${craftedAny} 件）` };
  } catch (err) {
    return { ok: false, error: `递归合成失败: ${err.message}` };
  } finally {
    if (placedTablePos) {
      await reclaimPlacedWorkstation(bot, placedTablePos);
    }
  }
}
