// Safe native Elytra auto-glide follow helper (v6.0).
// Falls back cleanly to standard pathfinding when no elytra is available or ceiling is blocked.

import { Vec3 } from 'vec3';
import { stripNs } from './state.js';

export function hasElytraReady(bot) {
  const chestSlot = bot.inventory?.slots?.[6];
  if (chestSlot && stripNs(chestSlot.name) === 'elytra') {
    const dur = chestSlot.maxDurability ? chestSlot.maxDurability - (chestSlot.durabilityUsed || 0) : 432;
    return dur > 10;
  }
  const invElytra = (bot.inventory?.items?.() || []).find((it) => stripNs(it.name) === 'elytra' && it.count > 0);
  return Boolean(invElytra);
}

function isSkyClear(bot, pos, height = 6) {
  if (!bot.blockAt) return false;
  for (let dy = 2; dy <= height; dy++) {
    const blk = bot.blockAt(new Vec3(Math.floor(pos.x), Math.floor(pos.y + dy), Math.floor(pos.z)));
    if (blk && blk.boundingBox === 'block') return false;
  }
  return true;
}

export async function glideTowardPos(bot, store, targetPos, opts = {}) {
  if (!bot?.entity?.position || !targetPos) {
    return { ok: false, fallback: true, error: '目标坐标无效' };
  }
  const origin = bot.entity.position;
  const dist = origin.distanceTo(targetPos);
  if (dist < 20) {
    return { ok: false, fallback: true, error: '距离太近（<20格），直接走过去更快' };
  }
  if (!hasElytraReady(bot)) {
    return { ok: false, fallback: true, error: '没有可用鞘翅或耐久过低，已改用地面寻路' };
  }
  if (!isSkyClear(bot, origin, 6)) {
    return { ok: false, fallback: true, error: '头顶空间受阻，无法安全起飞，已改用地面寻路' };
  }

  try {
    const elytraItem = (bot.inventory?.items?.() || []).find((it) => stripNs(it.name) === 'elytra');
    const torso = bot.inventory?.slots?.[6];
    if ((!torso || stripNs(torso.name) !== 'elytra') && elytraItem && typeof bot.equip === 'function') {
      await bot.equip(elytraItem, 'torso');
    }

    const dx = targetPos.x - origin.x;
    const dz = targetPos.z - origin.z;
    const yaw = Math.atan2(-dx, -dz);
    await bot.look?.(yaw, -0.25, true);
    bot.setControlState?.('jump', true);
    await new Promise((r) => setTimeout(r, 180));
    bot.setControlState?.('jump', false);

    if (typeof bot.elytraFly === 'function') {
      await bot.elytraFly();
    } else if (bot._client?.write) {
      bot._client.write('entity_action', { entityId: bot.entity.id, actionId: 8, jumpBoost: 0 });
    }

    // Use 1 firework rocket boost if requested and available
    if (opts.useFirework !== false) {
      const fw = (bot.inventory?.items?.() || []).find((it) => stripNs(it.name) === 'firework_rocket');
      if (fw && typeof bot.equip === 'function') {
        await bot.equip(fw, 'hand');
        bot.activateItem?.();
      }
    }
    store?.emitEvent?.('elytra_glide', '已展开鞘翅朝目标滑翔飞行！');
    return { ok: true, fallback: false, distance: Math.round(dist), message: `已展开鞘翅起飞（目标距离 ${Math.round(dist)} 格）！` };
  } catch (e) {
    return { ok: false, fallback: true, error: `鞘翅起飞受阻：${String(e?.message || e).slice(0, 80)}` };
  }
}
