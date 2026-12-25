// Animal breeding & livestock helper for Mineflayer companion (v6.0).

import pkgPathfinder from 'mineflayer-pathfinder';
import { isPosInDeepDark } from './reflex.js';
import { stripNs } from './state.js';

const { goals } = pkgPathfinder;

export const BREED_FOOD_MAP = {
  cow: ['wheat'],
  mooshroom: ['wheat'],
  sheep: ['wheat'],
  goat: ['wheat'],
  pig: ['carrot', 'potato', 'beetroot'],
  chicken: ['wheat_seeds', 'melon_seeds', 'pumpkin_seeds', 'beetroot_seeds', 'torchflower_seeds'],
  rabbit: ['dandelion', 'carrot', 'golden_carrot'],
  wolf: ['cooked_beef', 'cooked_porkchop', 'cooked_mutton', 'cooked_chicken', 'beef', 'porkchop', 'mutton'],
  cat: ['cod', 'salmon'],
  horse: ['golden_carrot', 'golden_apple'],
  donkey: ['golden_carrot', 'golden_apple'],
  llama: ['hay_block'],
  bee: ['dandelion', 'poppy', 'cornflower', 'oxeye_daisy'],
};

const FEED_COOLDOWN_MS = 5 * 60 * 1000;
const _recentFedMap = new Map(); // entityId -> timestamp

export function resetBreedCooldowns() {
  _recentFedMap.clear();
}

export function findBreedingFood(bot, mobName) {
  const key = stripNs(mobName);
  const foods = BREED_FOOD_MAP[key];
  if (!foods) return null;
  const items = bot.inventory?.items?.() || [];
  for (const fname of foods) {
    const found = items.find((it) => stripNs(it.name) === fname && it.count > 0);
    if (found) return found;
  }
  return null;
}

export async function breedNearbyAnimals(bot, store, opts = {}) {
  const maxDist = Math.max(4, Math.min(28, Number(opts.maxDist || 18)));
  const maxFed = Math.max(1, Math.min(16, Number(opts.maxPairs || 6) * 2));
  const now = Date.now();

  // Prune stale cooldowns
  for (const [id, at] of _recentFedMap.entries()) {
    if (now - at > FEED_COOLDOWN_MS) _recentFedMap.delete(id);
  }

  const origin = bot.entity?.position;
  if (!origin) return { ok: false, error: '实体坐标尚未就绪' };

  const candidates = Object.values(bot.entities || {})
    .filter((e) => {
      if (!e || !e.position) return false;
      const name = stripNs(e.name);
      if (!BREED_FOOD_MAP[name]) return false;
      if (e.metadata && e.metadata[16] === true) return false; // skip babies when detectable
      if (_recentFedMap.has(e.id)) return false;
      if (origin.distanceTo(e.position) > maxDist) return false;
      if (isPosInDeepDark(bot, e.position)) return false;
      return findBreedingFood(bot, name) !== null;
    })
    .sort((a, b) => origin.distanceTo(a.position) - origin.distanceTo(b.position));

  if (!candidates.length) {
    return { ok: false, fedCount: 0, species: {}, error: '附近没有可喂养的成年动物，或背包里缺少小麦/胡萝卜/种子' };
  }

  let fedCount = 0;
  const species = {};

  for (const ent of candidates) {
    if (fedCount >= maxFed) break;
    const name = stripNs(ent.name);
    const food = findBreedingFood(bot, name);
    if (!food) continue;

    try {
      if (bot.pathfinder?.goto && bot.entity.position.distanceTo(ent.position) > 3.0) {
        await bot.pathfinder.goto(new goals.GoalNear(ent.position.x, ent.position.y, ent.position.z, 2.2));
      }
      await bot.equip(food, 'hand');
      if (typeof bot.lookAt === 'function') {
        await bot.lookAt(ent.position.offset(0, ent.height ? ent.height * 0.6 : 0.7, 0));
      }
      await bot.activateEntity(ent);
      _recentFedMap.set(ent.id, Date.now());
      fedCount += 1;
      species[name] = (species[name] || 0) + 1;
      await new Promise((r) => setTimeout(r, 220));
    } catch {
      // Skip animal if moved away or interaction failed
    }
  }

  const desc = Object.entries(species).map(([k, v]) => `${k}×${v}`).join('、');
  return {
    ok: fedCount > 0,
    fedCount,
    species,
    message: fedCount > 0 ? `喂完啦！共喂养 ${fedCount} 只小动物（${desc}），它们马上就会贴贴繁殖～` : '没能成功喂到动物，可能跑太远或被栅栏挡住啦',
  };
}
