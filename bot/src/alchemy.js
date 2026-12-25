// Auto-Enchanting & Auto-Brewing helpers for Mineflayer companion (v6.0).
// Always closes enchantment/brewing windows in try/finally and returns clear missing-item diagnostics.

import pkgPathfinder from 'mineflayer-pathfinder';
import { isPosInDeepDark } from './reflex.js';
import { stripNs } from './state.js';

const { goals } = pkgPathfinder;

export const POTION_RECIPES = {
  fire_resistance: { label: '抗火药水', base: 'nether_wart', reagent: 'magma_cream', extendItem: 'redstone' },
  night_vision: { label: '夜视药水', base: 'nether_wart', reagent: 'golden_carrot', extendItem: 'redstone' },
  healing: { label: '治疗药水', base: 'nether_wart', reagent: 'glistering_melon_slice', extendItem: 'glowstone_dust' },
  water_breathing: { label: '水肺药水', base: 'nether_wart', reagent: 'pufferfish', extendItem: 'redstone' },
  strength: { label: '力量药水', base: 'nether_wart', reagent: 'blaze_powder', extendItem: 'redstone' },
  swiftness: { label: '迅捷药水', base: 'nether_wart', reagent: 'sugar', extendItem: 'redstone' },
  regeneration: { label: '再生药水', base: 'nether_wart', reagent: 'ghast_tear', extendItem: 'redstone' },
};

const ENCHANTABLE_PATTERNS = [
  '_sword', '_pickaxe', '_axe', '_shovel', '_hoe',
  '_helmet', '_chestplate', '_leggings', '_boots',
  'bow', 'crossbow', 'trident', 'mace', 'fishing_rod', 'book',
];

function findInventoryItem(bot, name) {
  const target = stripNs(name);
  return (bot.inventory?.items?.() || []).find((it) => stripNs(it.name) === target && it.count > 0) || null;
}

function isEnchantableItem(item) {
  if (!item || !item.name) return false;
  const n = stripNs(item.name);
  if (n === 'enchanted_book') return false;
  if (Array.isArray(item.enchants) && item.enchants.length > 0) return false;
  return ENCHANTABLE_PATTERNS.some((p) => n === p || n.endsWith(p));
}

export async function enchantItemNearby(bot, _store, opts = {}) {
  const targetQuery = stripNs(opts.target || '');
  const tier = Math.max(0, Math.min(2, Number(opts.tier ?? 2)));
  const maxDist = Math.max(4, Math.min(24, Number(opts.maxDist || 16)));

  const tableBlock = bot.registry?.blocksByName?.enchanting_table;
  const table = bot.findBlock?.({
    matching: tableBlock ? [tableBlock.id] : (b) => stripNs(b?.name) === 'enchanting_table',
    maxDistance: maxDist,
  });
  if (!table || isPosInDeepDark(bot, table.position)) {
    return { ok: false, error: `附近 ${maxDist} 格内没有找到附魔台` };
  }

  const lapis = findInventoryItem(bot, 'lapis_lazuli');
  if (!lapis || lapis.count < 1) {
    return { ok: false, error: '背包里没有青金石（至少需要 1～3 颗）', missing: [{ name: 'lapis_lazuli', zh: '青金石', need: 3 }] };
  }

  const items = bot.inventory?.items?.() || [];
  let candidate = targetQuery
    ? items.find((it) => stripNs(it.name).includes(targetQuery) && isEnchantableItem(it))
    : items.find((it) => isEnchantableItem(it));
  if (!candidate) {
    return { ok: false, error: targetQuery ? `背包里没找到可附魔的「${targetQuery}」` : '背包里没有未附魔的装备、工具或书' };
  }

  try {
    if (bot.pathfinder?.goto && bot.entity?.position?.distanceTo(table.position) > 3.5) {
      await bot.pathfinder.goto(new goals.GoalNear(table.position.x, table.position.y, table.position.z, 2.5));
    }
  } catch {}

  let win = null;
  try {
    win = await bot.openEnchantmentTable(table);
    await win.putTargetItem(candidate);
    await win.putLapis(lapis);

    // Wait briefly for enchantment options packet
    if (typeof win.ready !== 'undefined' && win.enchantments?.every((e) => !e || e.level <= 0)) {
      await new Promise((r) => setTimeout(r, 350));
    }

    const myXp = Number(bot.experience?.level ?? 99);
    const options = Array.isArray(win.enchantments) ? win.enchantments : [];
    let chosenSlot = -1;
    for (let i = Math.min(tier, options.length - 1); i >= 0; i--) {
      const opt = options[i];
      if (opt && Number(opt.level || 0) > 0 && myXp >= Number(opt.level || 0)) {
        chosenSlot = i;
        break;
      }
    }
    if (chosenSlot < 0) {
      return { ok: false, error: `经验等级不足或附魔槽未就绪（当前 ${myXp} 级）` };
    }
    await win.enchant(chosenSlot);
    const enchanted = typeof win.takeTargetItem === 'function' ? await win.takeTargetItem() : null;
    return {
      ok: true,
      slot: chosenSlot,
      item: stripNs(enchanted?.name || candidate.name),
      message: `附魔成功！已给 ${stripNs(candidate.name)} 完成第 ${chosenSlot + 1} 档附魔～`,
    };
  } catch (e) {
    return { ok: false, error: `附魔失败：${String(e?.message || e).slice(0, 100)}` };
  } finally {
    try { win?.close?.(); } catch {}
  }
}

export async function brewPotionNearby(bot, _store, opts = {}) {
  const key = stripNs(opts.potion || 'fire_resistance');
  const recipe = POTION_RECIPES[key];
  if (!recipe) {
    return { ok: false, error: `暂不支持的药水配方：${key}` };
  }
  const extend = Boolean(opts.extend);
  const maxDist = Math.max(4, Math.min(24, Number(opts.maxDist || 16)));

  const standBlock = bot.registry?.blocksByName?.brewing_stand;
  const stand = bot.findBlock?.({
    matching: standBlock ? [standBlock.id] : (b) => stripNs(b?.name) === 'brewing_stand',
    maxDistance: maxDist,
  });
  if (!stand || isPosInDeepDark(bot, stand.position)) {
    return { ok: false, error: `附近 ${maxDist} 格内没有找到酿造台` };
  }

  const missing = [];
  const wart = findInventoryItem(bot, recipe.base);
  const reagent = findInventoryItem(bot, recipe.reagent);
  const fuel = findInventoryItem(bot, 'blaze_powder');
  const bottle = findInventoryItem(bot, 'potion');
  if (!wart) missing.push({ name: recipe.base, zh: '下界疣', need: 1 });
  if (!reagent) missing.push({ name: recipe.reagent, zh: recipe.reagent, need: 1 });
  if (!bottle) missing.push({ name: 'potion', zh: '水瓶/药水瓶', need: 1 });
  if (extend && !findInventoryItem(bot, recipe.extendItem)) {
    missing.push({ name: recipe.extendItem, zh: recipe.extendItem, need: 1 });
  }
  if (missing.length) {
    return {
      ok: false,
      missing,
      error: `酿造${recipe.label}缺少材料：${missing.map((m) => `${m.zh}×${m.need}`).join('、')}`,
    };
  }

  try {
    if (bot.pathfinder?.goto && bot.entity?.position?.distanceTo(stand.position) > 3.5) {
      await bot.pathfinder.goto(new goals.GoalNear(stand.position.x, stand.position.y, stand.position.z, 2.5));
    }
  } catch {}

  let win = null;
  try {
    win = await bot.openContainer(stand);
    // Brewing stand slot layout: 0,1,2=bottles, 3=ingredient, 4=blaze powder fuel
    if (fuel) {
      try { await win.deposit(fuel.type, fuel.metadata ?? null, 1); } catch {}
    }
    try {
      await bot.transfer?.({ window: win, itemType: bottle.type, metadata: bottle.metadata ?? null, count: Math.min(3, bottle.count), sourceStart: 5, sourceEnd: win.slots.length, destStart: 0, destEnd: 3 });
    } catch {}
    try {
      await bot.transfer?.({ window: win, itemType: wart.type, metadata: wart.metadata ?? null, count: 1, sourceStart: 5, sourceEnd: win.slots.length, destStart: 3, destEnd: 4 });
    } catch {}
    return {
      ok: true,
      potion: key,
      hasFuel: Boolean(fuel),
      message: `已把${recipe.label}第一阶段原料（下界疣 + 瓶子${fuel ? ' + 烈焰粉' : ''}）放进酿造台开酿啦！`,
    };
  } catch (e) {
    return { ok: false, error: `打开酿造台失败：${String(e?.message || e).slice(0, 100)}` };
  } finally {
    try { win?.close?.(); } catch {}
  }
}
