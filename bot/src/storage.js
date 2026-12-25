// Smart categorized chest sorting for Mineflayer companion (v6.0).
// Always closes container windows inside try/finally and respects Deep Dark exclusion.

import pkgPathfinder from 'mineflayer-pathfinder';
import { isPosInDeepDark } from './reflex.js';
import { stripNs } from './state.js';

const { goals } = pkgPathfinder;

export const ITEM_CATEGORIES = {
  ores: {
    label: '矿石金属',
    keywords: [
      'ore', 'ingot', 'nugget', 'raw_iron', 'raw_gold', 'raw_copper', 'diamond', 'emerald',
      'lapis_lazuli', 'coal', 'charcoal', 'amethyst', 'quartz', 'netherite', 'ancient_debris',
      'iron_block', 'gold_block', 'diamond_block', 'emerald_block', 'copper_block', 'redstone_block',
    ],
  },
  redstone: {
    label: '红石生电',
    keywords: [
      'redstone', 'repeater', 'comparator', 'observer', 'piston', 'hopper', 'dropper',
      'dispenser', 'lever', 'button', 'pressure_plate', 'tripwire', 'daylight', 'target',
      'rail', 'minecart', 'slime_block', 'honey_block', 'sculk', 'tnt', 'note_block',
    ],
  },
  wood: {
    label: '木材林产',
    keywords: [
      '_log', '_wood', '_planks', '_sapling', '_leaves', 'stick', '_fence', '_gate',
      '_door', '_trapdoor', '_stairs', '_slab', '_sign', 'bamboo', 'crimson_stem', 'warped_stem',
    ],
  },
  food_farm: {
    label: '食物农产',
    keywords: [
      'wheat', 'carrot', 'potato', 'beetroot', 'bread', 'apple', 'melon', 'pumpkin',
      'sugar', 'cookie', 'cake', 'berry', 'cooked_', 'beef', 'porkchop', 'mutton',
      'chicken', 'salmon', 'cod', 'stew', 'soup', 'seed', 'nether_wart', 'cocoa', 'egg',
      'honey_bottle', 'bone_meal', 'hay_block',
    ],
  },
  gear: {
    label: '装备工具',
    keywords: [
      '_sword', '_pickaxe', '_axe', '_shovel', '_hoe', '_helmet', '_chestplate',
      '_leggings', '_boots', 'shield', 'bow', 'crossbow', 'arrow', 'trident', 'mace',
      'elytra', 'shears', 'flint_and_steel', 'fishing_rod', 'bucket', 'spyglass', 'totem',
    ],
  },
  mob_loot: {
    label: '怪物战利',
    keywords: [
      'rotten_flesh', 'bone', 'string', 'spider_eye', 'gunpowder', 'ender_pearl',
      'blaze_rod', 'blaze_powder', 'ghast_tear', 'slime_ball', 'magma_cream', 'leather',
      'feather', 'phantom_membrane', 'prismarine', 'shulker_shell', 'ink_sac', 'breeze_rod',
    ],
  },
  blocks: {
    label: '建筑方块',
    keywords: [
      'stone', 'cobble', 'deepslate', 'dirt', 'sand', 'gravel', 'clay', 'terracotta',
      'concrete', 'glass', 'brick', 'granite', 'diorite', 'andesite', 'tuff', 'basalt',
      'netherrack', 'blackstone', 'end_stone', 'obsidian', 'wool', 'calcite', 'mud',
    ],
  },
};

export function classifyItemCategory(rawName) {
  const name = stripNs(rawName);
  if (!name) return 'misc';
  // Check gear FIRST so diamond_sword / iron_pickaxe / netherite_helmet never fall into ores!
  const checkOrder = ['gear', 'redstone', 'food_farm', 'mob_loot', 'wood', 'ores', 'blocks'];
  for (const cat of checkOrder) {
    const spec = ITEM_CATEGORIES[cat];
    if (spec && spec.keywords.some((kw) => name === kw || name.includes(kw))) {
      return cat;
    }
  }
  return 'misc';
}

function dominantCategoryOfItems(items = []) {
  const score = new Map();
  for (const it of items) {
    if (!it || !it.name || !it.count) continue;
    const cat = classifyItemCategory(it.name);
    if (cat === 'misc') continue;
    score.set(cat, (score.get(cat) || 0) + Number(it.count || 0));
  }
  let bestCat = null;
  let bestScore = 0;
  for (const [c, v] of score.entries()) {
    if (v > bestScore) {
      bestCat = c;
      bestScore = v;
    }
  }
  return bestCat;
}

export async function sortChestsSmart(bot, store, opts = {}) {
  const maxDist = Math.max(4, Math.min(24, Number(opts.maxDist || 16)));
  const isProtected = typeof opts.isProtectedItem === 'function' ? opts.isProtectedItem : () => false;

  const containerIds = [];
  for (const name of ['chest', 'trapped_chest', 'barrel']) {
    const b = bot.registry?.blocksByName?.[name];
    if (b?.id !== undefined) containerIds.push(b.id);
  }
  if (!containerIds.length && !bot.findBlocks) {
    return { ok: false, error: '当前版本无法识别箱子方块' };
  }

  const found = (bot.findBlocks?.({
    matching: containerIds,
    maxDistance: maxDist,
    count: 16,
  }) || []).filter((pos) => !isPosInDeepDark(bot, pos));

  if (!found.length) {
    return { ok: false, error: `周围 ${maxDist} 格内没有找到可用箱子或木桶` };
  }

  // Gather chest summaries (prefer live peek or prior scan cache)
  const chestEntries = [];
  const seenKeys = new Set();
  const dim = String(bot.game?.dimension || 'minecraft:overworld');

  for (const pos of found) {
    const key = `${Math.floor(pos.x)},${Math.floor(pos.y)},${Math.floor(pos.z)}`;
    if (seenKeys.has(key)) continue;
    seenKeys.add(key);
    const block = bot.blockAt?.(pos);
    if (!block) continue;

    // Lookup existing cached chest info for faster category matching
    const cached = (store.scannedChests || []).find(
      (c) => Math.abs(c.x - pos.x) <= 1 && c.y === Math.floor(pos.y) && Math.abs(c.z - pos.z) <= 1
    );
    chestEntries.push({
      pos,
      block,
      items: cached?.items || [],
      category: cached ? dominantCategoryOfItems(cached.items) : null,
      isEmpty: cached ? (cached.items || []).length === 0 : false,
    });
  }

  // Group non-protected inventory items by category
  const invItems = (bot.inventory?.items?.() || []).filter((it) => it && it.count > 0 && !isProtected(it.name));
  if (!invItems.length) {
    return { ok: true, movedTotal: 0, chestsUsed: 0, byCategory: {}, message: '背包里没有需要归类的多余物品啦～' };
  }

  const buckets = new Map();
  for (const it of invItems) {
    const cat = classifyItemCategory(it.name);
    if (!buckets.has(cat)) buckets.set(cat, []);
    buckets.get(cat).push(it);
  }

  // Assign each category to the best matching chest (or an empty/least-full unassigned chest)
  const assignedChestByCat = new Map();
  const usedIndices = new Set();

  for (const cat of buckets.keys()) {
    let idx = chestEntries.findIndex((c, i) => !usedIndices.has(i) && c.category === cat);
    if (idx < 0) {
      idx = chestEntries.findIndex((c, i) => !usedIndices.has(i) && (c.category === null || c.isEmpty));
    }
    if (idx < 0) {
      idx = chestEntries.findIndex((c) => c.category === cat);
    }
    if (idx < 0) {
      idx = 0;
    }
    assignedChestByCat.set(cat, chestEntries[idx]);
    usedIndices.add(idx);
  }

  let movedTotal = 0;
  const byCategory = {};
  const touchedChests = new Set();

  for (const [cat, items] of buckets.entries()) {
    const target = assignedChestByCat.get(cat);
    if (!target) continue;
    try {
      if (bot.pathfinder?.goto && bot.entity?.position?.distanceTo(target.pos) > 3.5) {
        await bot.pathfinder.goto(new goals.GoalNear(target.pos.x, target.pos.y, target.pos.z, 2.5));
      }
    } catch {}

    let win = null;
    try {
      win = await bot.openContainer(target.block);
      for (const it of items) {
        const liveItem = (bot.inventory?.items?.() || []).find((x) => x.name === it.name && x.count > 0);
        if (!liveItem) continue;
        try {
          await win.deposit(liveItem.type, liveItem.metadata ?? null, liveItem.count);
          movedTotal += liveItem.count;
          byCategory[cat] = (byCategory[cat] || 0) + liveItem.count;
        } catch {
          // Chest might be full for this item stack; keep going
        }
      }
      const contents = typeof win.containerItems === 'function' ? win.containerItems() : [];
      store.upsertScannedChest?.({
        x: target.pos.x,
        y: target.pos.y,
        z: target.pos.z,
        dimension: dim,
        kind: stripNs(target.block.name),
        label: ITEM_CATEGORIES[cat]?.label || '杂物',
        items: contents.map((ci) => ({ name: ci.name, count: ci.count })),
      });
      touchedChests.add(`${Math.floor(target.pos.x)},${Math.floor(target.pos.y)},${Math.floor(target.pos.z)}`);
    } catch {
      // Skip unreachable or locked container cleanly
    } finally {
      try { win?.close?.(); } catch {}
    }
  }

  const labelSummary = Object.entries(byCategory)
    .map(([cat, cnt]) => `${ITEM_CATEGORIES[cat]?.label || '杂物'}×${cnt}`)
    .join('、');
  return {
    ok: true,
    movedTotal,
    chestsUsed: touchedChests.size,
    byCategory,
    message: movedTotal > 0
      ? `分类理箱完成！共归类 ${movedTotal} 件物品到 ${touchedChests.size} 个箱子（${labelSummary}）`
      : '箱子已满或没有可存入的新物品～',
  };
}
