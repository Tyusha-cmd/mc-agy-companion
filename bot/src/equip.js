// Pure-JS auto-armor, best-tool (with durability guard), and best-weapon helper (zero native addons).

const MATERIAL_SCORE = {
  netherite: 70,
  diamond: 60,
  iron: 45,
  copper: 34,
  chainmail: 32,
  golden: 25,
  turtle: 36,
  leather: 15,
  stone: 25,
  wooden: 12,
};

const ARMOR_SLOTS = [
  { dest: 'head', slotIdx: 5, suffixes: ['_helmet', 'turtle_helmet'] },
  { dest: 'torso', slotIdx: 6, suffixes: ['_chestplate'] },
  { dest: 'legs', slotIdx: 7, suffixes: ['_leggings'] },
  { dest: 'feet', slotIdx: 8, suffixes: ['_boots'] },
];

function getRemainingDurability(item) {
  if (!item) return Infinity;
  const maxD = Number(item.maxDurability || 0);
  if (!Number.isFinite(maxD) || maxD <= 0) return Infinity;
  const used = Number(item.durabilityUsed ?? item.nbt?.value?.Damage?.value ?? 0);
  if (!Number.isFinite(used)) return Infinity;
  return maxD - used;
}

function getEnchantBonus(item) {
  try {
    const ench = item?.enchants || item?.nbt?.value?.Enchantments?.value?.value || [];
    if (!Array.isArray(ench)) return 0;
    let bonus = 0;
    for (const e of ench) {
      const lvl = Number(e?.lvl || e?.level || 1);
      bonus += Number.isFinite(lvl) ? lvl * 2.5 : 0;
    }
    return bonus;
  } catch {
    return 0;
  }
}

function scoreMaterial(name) {
  const s = String(name || '').toLowerCase();
  for (const [mat, val] of Object.entries(MATERIAL_SCORE)) {
    if (s.startsWith(`${mat}_`) || (mat === 'turtle' && s === 'turtle_helmet')) {
      return val;
    }
  }
  return 10;
}

export async function equipBestArmor(bot) {
  if (!bot || !bot.inventory || !bot.entity) return 0;
  const items = bot.inventory.items() || [];
  let equipped = 0;
  for (const slot of ARMOR_SLOTS) {
    const candidates = items.filter((it) => {
      const n = String(it.name || '');
      if (getRemainingDurability(it) < 3) return false;
      return slot.suffixes.some((suf) => (suf.startsWith('_') ? n.endsWith(suf) : n === suf));
    });
    if (!candidates.length) continue;

    const current = bot.inventory.slots?.[slot.slotIdx] || null;
    const curScore = current ? scoreMaterial(current.name) + getEnchantBonus(current) : -1;
    let best = null;
    let bestScore = curScore;
    for (const it of candidates) {
      const sc = scoreMaterial(it.name) + getEnchantBonus(it);
      if (sc > bestScore) {
        bestScore = sc;
        best = it;
      }
    }
    if (best) {
      try {
        await bot.equip(best, slot.dest);
        equipped += 1;
      } catch {}
    }
  }
  return equipped;
}

export async function equipBestTool(bot, block) {
  if (!bot || !block || !bot.inventory) return null;
  const items = (bot.inventory.items() || []).filter((it) => getRemainingDurability(it) >= 3);
  if (!items.length) return null;

  const bName = String(block.name || '').toLowerCase();
  const skipPickaxe = /dirt|grass_block|sand|gravel|soil|leaves|snow/.test(bName);
  const harvestTools = block.harvestTools || null;

  let bestItem = null;
  let bestTime = Infinity;

  try {
    bestTime = typeof block.digTime === 'function' ? block.digTime(null, false, false, false, [], {}) : Infinity;
  } catch {
    bestTime = Infinity;
  }

  for (const it of items) {
    if (skipPickaxe && String(it.name || '').endsWith('_pickaxe')) continue;
    if (harvestTools && !harvestTools[it.type]) {
      // Still allow non-harvestable check fallback only if no tool matches
      continue;
    }
    let dt = Infinity;
    try {
      if (typeof block.digTime === 'function') {
        dt = block.digTime(it.type, false, false, false, [], {});
      }
    } catch {
      continue;
    }
    if (Number.isFinite(dt) && dt < bestTime) {
      bestTime = dt;
      bestItem = it;
    }
  }

  // Fallback by tool class if digTime wasn't definitive
  if (!bestItem && harvestTools) {
    const valid = items.filter((it) => harvestTools[it.type]);
    valid.sort((a, b) => scoreMaterial(b.name) - scoreMaterial(a.name));
    bestItem = valid[0] || null;
  }

  if (bestItem) {
    try {
      await bot.equip(bestItem, 'hand');
      return bestItem;
    } catch {}
  }
  return null;
}

export async function equipBestWeapon(bot, { ensureShield = true } = {}) {
  if (!bot || !bot.inventory) return null;
  const items = (bot.inventory.items() || []).filter((it) => getRemainingDurability(it) >= 3);
  let best = null;
  let bestScore = -1;
  for (const it of items) {
    const n = String(it.name || '');
    const isSword = n.endsWith('_sword');
    const isAxe = n.endsWith('_axe');
    if (!isSword && !isAxe) continue;
    const base = isSword ? 15 : 10;
    const sc = base + scoreMaterial(n) + getEnchantBonus(it);
    if (sc > bestScore) {
      bestScore = sc;
      best = it;
    }
  }

  if (best) {
    try {
      await bot.equip(best, 'hand');
    } catch {}
  }
  // Preserve or equip shield in offhand
  if (ensureShield) {
    const offhand = bot.inventory.slots?.[45] || null;
    if (!offhand || offhand.name !== 'shield') {
      const shield = items.find((it) => it.name === 'shield');
      if (shield) {
        try {
          await bot.equip(shield, 'off-hand');
        } catch {}
      }
    }
  }
  return best;
}

export function hasGoldArmor(bot) {
  if (!bot || !bot.inventory) return false;
  for (let s = 5; s <= 8; s++) {
    const it = bot.inventory.slots?.[s];
    if (it && String(it.name || '').startsWith('golden_')) return true;
  }
  return false;
}

export { getRemainingDurability };
