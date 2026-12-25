// Tactical zero-LLM survival reflex FSM (250ms tick): hazard avoidance, lava/fire/drowning escape,
// Creeper dodge + shield block, low-HP retreat + eat best food, unstuck watchdog, item pickup & elbow room.

import pkgPathfinder from 'mineflayer-pathfinder';
import { Vec3 } from 'vec3';
import { hasGoldArmor } from './equip.js';

const { goals } = pkgPathfinder;

export const HAZARD_BLOCKS = [
  'lava',
  'flowing_lava',
  'fire',
  'soul_fire',
  'magma_block',
  'cactus',
  'sweet_berry_bush',
  'powder_snow',
  'wither_rose',
  'campfire',
  'soul_campfire',
];

export const BANNED_FOODS = new Set([
  'rotten_flesh',
  'pufferfish',
  'poisonous_potato',
  'spider_eye',
  'chorus_fruit',
  'suspicious_stew',
  'chicken',
]);

export const PREFERRED_FOODS = [
  'golden_carrot',
  'cooked_beef',
  'cooked_porkchop',
  'cooked_mutton',
  'cooked_salmon',
  'baked_potato',
  'cooked_chicken',
  'cooked_cod',
  'bread',
  'apple',
];

const HOSTILE_NAMES = new Set([
  'zombie', 'skeleton', 'creeper', 'spider', 'cave_spider', 'witch',
  'enderman', 'pillager', 'vindicator', 'evoker', 'drowned', 'husk',
  'stray', 'bogged', 'phantom', 'slime', 'magma_cube', 'blaze', 'wither_skeleton',
]);

export const DEEP_DARK_TRIGGER_BLOCKS = [
  'sculk_shrieker',
  'sculk_sensor',
  'calibrated_sculk_sensor',
];

export const DEEP_DARK_BLOCKS = [
  'sculk_shrieker',
  'sculk_sensor',
  'calibrated_sculk_sensor',
  'sculk',
  'sculk_vein',
  'sculk_catalyst',
  'reinforced_deepslate',
];

export function isBiomeDeepDark(bot, pos) {
  if (!bot || !pos) return false;
  try {
    const blk = bot.blockAt?.(pos);
    const biomeName = String(blk?.biome?.name || '').toLowerCase();
    if (biomeName.includes('deep_dark')) return true;
    const biomeId = blk?.biome?.id ?? bot.world?.getBiome?.(pos);
    if (biomeId !== undefined && biomeId !== null) {
      const regName = String(bot.registry?.biomes?.[biomeId]?.name || bot.registry?.biomesArray?.find?.((b) => b.id === biomeId)?.name || '').toLowerCase();
      if (regName.includes('deep_dark')) return true;
    }
  } catch {}
  return false;
}

export function detectDeepDarkThreat(bot, pos) {
  if (!bot || !pos) return null;
  // 1. Warden entity within 28m
  let nearestWarden = null;
  let wardenDist = 28;
  for (const ent of Object.values(bot.entities || {})) {
    if (!ent || !ent.position || ent.name !== 'warden') continue;
    const d = ent.position.distanceTo(pos);
    if (d < wardenDist) {
      wardenDist = d;
      nearestWarden = ent;
    }
  }
  if (nearestWarden) {
    return { level: 'warden', pos: nearestWarden.position, dist: wardenDist, reason: '监守者靠近' };
  }

  // 2. Active vibration/summon blocks (shrieker / sensor) within 12m
  const triggerSet = new Set(DEEP_DARK_TRIGGER_BLOCKS);
  const triggerBlk = bot.findBlock?.({
    point: pos,
    matching: (b) => b && triggerSet.has(String(b.name || '').replace(/^minecraft:/, '')),
    maxDistance: 12,
  });
  if (triggerBlk) {
    return {
      level: 'shrieker',
      pos: triggerBlk.position,
      dist: triggerBlk.position.distanceTo(pos),
      reason: `发现${triggerBlk.name.includes('shrieker') ? '幽匿尖啸体' : '幽匿感测体'}`,
    };
  }

  // 3. Darkness status effect (ID 32 in MC 26.1/26.2 registry; resolve dynamically to avoid +1 offset bugs)
  try {
    const effects = bot.entity?.effects || {};
    const darkEntry = bot.registry?.effectsArray?.find?.((e) => String(e.name || '').toLowerCase() === 'darkness');
    const darkId = darkEntry?.id ?? 32;
    if (effects[darkId]) {
      return { level: 'darkness', pos: pos.clone(), dist: 0, reason: '中了黑暗效果' };
    }
  } catch {}

  // 4. Deep Dark biome check
  if (isBiomeDeepDark(bot, pos)) {
    return { level: 'biome', pos: pos.clone(), dist: 0, reason: '处于深暗之域群系' };
  }

  // 5. Passive sculk / ancient city blocks within 8m
  const sculkSet = new Set(DEEP_DARK_BLOCKS);
  const sculkBlk = bot.findBlock?.({
    point: pos,
    matching: (b) => b && sculkSet.has(String(b.name || '').replace(/^minecraft:/, '')),
    maxDistance: 8,
  });
  if (sculkBlk) {
    return {
      level: 'sculk',
      pos: sculkBlk.position,
      dist: sculkBlk.position.distanceTo(pos),
      reason: '附近发现幽匿方块/古城遗迹',
    };
  }
  return null;
}

export function isPosInDeepDark(bot, pos) {
  if (!bot || !pos) return false;
  if (isBiomeDeepDark(bot, pos)) return true;
  const triggerSet = new Set(DEEP_DARK_TRIGGER_BLOCKS);
  const trig = bot.findBlock?.({
    point: pos,
    matching: (b) => b && triggerSet.has(String(b.name || '').replace(/^minecraft:/, '')),
    maxDistance: 10,
  });
  if (trig) return true;
  const sculkSet = new Set(DEEP_DARK_BLOCKS);
  const sculk = bot.findBlock?.({
    point: pos,
    matching: (b) => b && sculkSet.has(String(b.name || '').replace(/^minecraft:/, '')),
    maxDistance: 5,
  });
  return Boolean(sculk);
}

export function hardenMovements(bot, Movements) {
  const mv = new Movements(bot);
  mv.canDig = true;
  mv.allow1by1towers = false;
  mv.dontCreateFlow = true;
  mv.liquidCost = 10;
  mv.maxDropDown = 3;
  try {
    const scaf = ['cobblestone', 'dirt', 'netherrack']
      .map((n) => bot.registry.blocksByName[n]?.id)
      .filter((id) => typeof id === 'number');
    if (scaf.length) mv.scafoldingBlocks = scaf;
    for (const hName of HAZARD_BLOCKS) {
      const b = bot.registry.blocksByName[hName];
      if (b && mv.blocksToAvoid) mv.blocksToAvoid.add(b.id);
    }
    for (const dName of DEEP_DARK_BLOCKS) {
      const b = bot.registry.blocksByName[dName];
      if (!b) continue;
      if (mv.blocksToAvoid) mv.blocksToAvoid.add(b.id);
      if (mv.blocksCantBreak) mv.blocksCantBreak.add(b.id);
    }
  } catch {}
  return mv;
}

export function shouldTriggerWaterMlg(bot, isNether = false) {
  if (isNether || !bot || !bot.entity) return { should: false, prep: false };
  if (bot.entity.onGround) return { should: false, prep: false };
  const vy = Number(bot.entity.velocity?.y ?? 0);
  if (vy > -0.45) return { should: false, prep: false };
  const waterBucket = (bot.inventory?.items?.() || []).find((it) => it.name === 'water_bucket' && it.count > 0);
  if (!waterBucket) return { should: false, prep: false };
  const pos = bot.entity.position;
  for (let dy = 1; dy <= 8; dy++) {
    const blk = bot.blockAt?.(pos.offset(0, -dy, 0));
    if (!blk) continue;
    const nm = String(blk.name || '').toLowerCase();
    if (nm.includes('water')) return { should: false, prep: false };
    if (blk.boundingBox === 'block' || (nm !== 'air' && nm !== 'cave_air' && nm !== 'void_air' && !nm.includes('lava'))) {
      // Player eye height is ~1.62; water bucket raycast reach is ~4.5 blocks from eyes (~3.2 above feet)
      const inPlaceReach = dy <= 3.6;
      return { should: inPlaceReach, prep: !inPlaceReach, groundBlock: blk, waterBucket, dist: dy };
    }
  }
  return { should: false, prep: false };
}

export class SurvivalReflex {
  constructor(getBot, store, getBuilder, getSkills = null) {
    this.getBot = getBot;
    this.store = store;
    this.getBuilder = getBuilder;
    this.getSkills = getSkills;
    this._shieldActive = false;
    this._shieldUntil = 0;
    this._deepDarkSneakUntil = 0;
    this._lastDeepDarkScanAt = 0;
    this._lastDeepDarkWarnAt = 0;
    this._lastPos = null;
    this._stuckSince = 0;
    this._stuckCycle = 0;
    this._lastRetreatAt = 0;
    this._lastPiglinWarnAt = 0;
    this._lastLavaEscapeAt = 0;
    this._lastCreeperDodgeAt = 0;
    this._lastEatAt = 0;
    this._lastMlgAt = 0;
  }

  tryWaterMlg() {
    const bot = this.getBot();
    if (!bot || !bot.entity || !this.store.connected || !this.store.config.survivalReflexes) return false;
    const now = Date.now();
    if (now - this._lastMlgAt < 2200) return false;
    const dim = String(bot.game?.dimension || 'minecraft:overworld').toLowerCase();
    const isNether = dim.includes('nether');
    const check = shouldTriggerWaterMlg(bot, isNether);
    if (check.prep) {
      // Pre-equip water bucket and aim straight down while still high so placement fires in 1 packet on entry to reach
      const yaw = Number(bot.entity.yaw || 0);
      if (bot.heldItem?.name !== 'water_bucket') {
        Promise.resolve(bot.equip?.(check.waterBucket, 'hand')).catch(() => {});
      }
      Promise.resolve(bot.look?.(yaw, -Math.PI / 2, true)).catch(() => {});
      return false;
    }
    if (!check.should) return false;
    this._lastMlgAt = now;
    const yaw = Number(bot.entity.yaw || 0);
    const needEquip = bot.heldItem?.name !== 'water_bucket';
    const prep = needEquip ? Promise.resolve(bot.equip?.(check.waterBucket, 'hand')) : Promise.resolve();
    prep
      .then(() => bot.look?.(yaw, -Math.PI / 2, true))
      .then(() => bot.activateItem?.())
      .then(() => {
        // Also retry once via explicit block click if falling fast, then scoop water back after landing
        setTimeout(() => {
          try {
            if (bot.entity && !bot.entity.onGround && bot.heldItem?.name === 'water_bucket') {
              bot.activateItem?.();
            }
          } catch {}
        }, 60);
        setTimeout(() => {
          try {
            Promise.resolve(bot.look?.(bot.entity?.yaw ?? yaw, -Math.PI / 2, true))
              .then(() => {
                if (bot.heldItem?.name === 'bucket') bot.activateItem?.();
              })
              .catch(() => {});
          } catch {}
        }, 520);
      })
      .catch(() => {});
    this.store.recordReflex?.('mlgSaves', '水桶MLG防摔');
    this.store.emitEvent?.('mlg_save', '极限水桶落地保命成功！');
    return true;
  }

  _isCreeperSwelling(ent) {
    // Metadata indices can drift across MC 26.2 ViaProxy; always pair with <4.5m heuristic.
    try {
      const meta = ent.metadata || {};
      if (meta[16] === 1 || meta[16] === true || meta[18] === true) return true;
    } catch {}
    return false;
  }

  _releaseShieldIfNeeded(bot) {
    if (this._shieldActive && Date.now() > this._shieldUntil) {
      this._shieldActive = false;
      try { bot.deactivateItem(); } catch {}
    }
  }

  async _tryEatBestFood(bot) {
    if (Date.now() - this._lastEatAt < 3500) return false;
    if ((bot.food ?? 20) >= 20) return false;
    const inv = bot.inventory?.items() || [];
    for (const fname of PREFERRED_FOODS) {
      if (BANNED_FOODS.has(fname)) continue;
      const item = inv.find((it) => it.name === fname && !BANNED_FOODS.has(String(it.name || '').toLowerCase()));
      if (item) {
        this._lastEatAt = Date.now();
        try {
          if (bot.autoEat?.eat) {
            await bot.autoEat.eat({ food: item, offhand: false, equipOldItem: true });
          } else {
            await bot.equip(item, 'hand');
            await bot.consume();
          }
          return true;
        } catch {
          return false;
        }
      }
    }
    return false;
  }

  tick() {
    const bot = this.getBot();
    if (!bot || !bot.entity || !this.store.connected) return false;
    if (!this.store.config.survivalReflexes) {
      this._releaseShieldIfNeeded(bot);
      return false;
    }
    if (bot.isSleeping) {
      this._releaseShieldIfNeeded(bot);
      return false;
    }
    const builder = this.getBuilder ? this.getBuilder() : null;
    const bStatus = builder?.getStatus?.();
    if (bStatus && bStatus.status === 'building' && bStatus.mode === 'precise') {
      this._releaseShieldIfNeeded(bot);
      return false;
    }

    const now = Date.now();
    this._releaseShieldIfNeeded(bot);
    // 0. Priority #0: Water Bucket MLG fall-damage rescue
    if (this.tryWaterMlg()) return true;
    const pos = bot.entity.position;
    const dim = String(bot.game?.dimension || 'minecraft:overworld').toLowerCase();
    const isNether = dim.includes('nether');

    // 1. Lava / fire / magma escape (water bucket ONLY outside the_nether!)
    const here = bot.blockAt(pos);
    const feet = bot.blockAt(pos.offset(0, -0.2, 0));
    const inLava = (here && here.name.includes('lava')) || (feet && feet.name.includes('lava'));
    const onFire = Boolean(bot.entity.isOnFire || (here && (here.name === 'fire' || here.name === 'soul_fire')));

    if ((inLava || onFire) && now - this._lastLavaEscapeAt > 1800) {
      this._lastLavaEscapeAt = now;
      this.store.recordReflex('lavaEscapes', inLava ? '脱离岩浆' : '灭火避险');
      try { bot.pvp?.stop(); } catch {}

      if (!isNether) {
        const wBucket = bot.inventory?.items().find((it) => it.name === 'water_bucket');
        if (wBucket) {
          bot.equip(wBucket, 'hand')
            .then(() => bot.look(bot.entity.yaw, -Math.PI / 2, true))
            .then(() => bot.activateItem())
            .catch(() => {});
          this.store.emitEvent('lava_escape', '着火啦！赶紧倒水灭火！');
          return true;
        }
      }

      // Swim / path toward nearest non-lava solid edge
      try { bot.setControlState('jump', true); } catch {}
      const safe = bot.findBlock({
        matching: (b) => b && b.boundingBox === 'block' && !HAZARD_BLOCKS.includes(b.name),
        maxDistance: 8,
      });
      if (safe) {
        bot.pathfinder?.setGoal(new goals.GoalNear(safe.position.x, safe.position.y + 1, safe.position.z, 1));
      }
      this.store.emitEvent('lava_escape', isNether ? '下界岩浆险情！正在撤离（禁用放水）' : '遇到岩浆啦，快撤向安全地面！');
      return true;
    }

    // Nether piglin gold-armor warning
    if (isNether && now - this._lastPiglinWarnAt > 25000 && !hasGoldArmor(bot)) {
      const piglin = Object.values(bot.entities || {}).find(
        (e) => e && e.position && (e.name === 'piglin' || e.name === 'piglin_brute') && e.position.distanceTo(pos) < 12,
      );
      if (piglin) {
        this._lastPiglinWarnAt = now;
        this.store.emitEvent('nether_warn', '下界附近有猪灵，我没穿金甲要小心一点！');
      }
    }

    // 2. Drowning escape
    if ((bot.oxygenLevel ?? 20) <= 6) {
      try { bot.setControlState('jump', true); } catch {}
      this.store.recordReflex('', '上浮换气');
      const airBlock = bot.findBlock({
        matching: (b) => b && b.name === 'air' && b.position.y >= pos.y,
        maxDistance: 6,
      });
      if (airBlock) {
        bot.pathfinder?.setGoal(new goals.GoalBlock(airBlock.position.x, airBlock.position.y, airBlock.position.z));
      }
      return true;
    }

    // 2.5 Deep Dark / Sculk / Warden stealth avoidance (throttle block scan to every 500ms unless already in Deep Dark)
    if (this.store.inDeepDark || now - this._lastDeepDarkScanAt >= 500) {
      this._lastDeepDarkScanAt = now;
      const dd = detectDeepDarkThreat(bot, pos);
      this.store.inDeepDark = Boolean(dd);
      if (dd) {
        this._deepDarkSneakUntil = now + 2600;
        try { bot.setControlState('sprint', false); } catch {}
        try { bot.setControlState('sneak', true); } catch {}
        try { bot.pvp?.stop(); } catch {}
        try { this.getSkills?.()?.stopIfNoisy?.(); } catch {}

        // Retreat silently away from threat (or toward safe home/owner if threat is biome/darkness centered on bot)
        let dest = null;
        if (dd.dist > 0.25 && dd.pos) {
          const away = pos.minus(dd.pos);
          const len = Math.max(0.01, Math.hypot(away.x, away.z));
          dest = new Vec3(
            Math.round(pos.x + (away.x / len) * 12),
            Math.round(pos.y + (dd.level === 'warden' ? 0 : 2)),
            Math.round(pos.z + (away.z / len) * 12),
          );
        } else {
          const home = this.store.getWaypoint?.('home');
          if (home && home.dimension === dim) {
            dest = new Vec3(Math.round(home.x), Math.round(home.y), Math.round(home.z));
          } else {
            const ownerInfo = this.store.findOwnerEntity(bot);
            if (ownerInfo && !isPosInDeepDark(bot, ownerInfo.entity.position)) {
              const op = ownerInfo.entity.position;
              dest = new Vec3(Math.round(op.x), Math.round(op.y), Math.round(op.z));
            } else {
              dest = new Vec3(Math.round(pos.x), Math.round(pos.y + 4), Math.round(pos.z + 10));
            }
          }
        }
        bot.pathfinder?.setGoal(new goals.GoalNear(dest.x, dest.y, dest.z, 2));

        if (now - this._lastDeepDarkWarnAt > 8000) {
          this._lastDeepDarkWarnAt = now;
          this.store.recordReflex('deepDarkAvoids', dd.level === 'warden' ? '躲避监守者' : '绕避深暗之域');
          this.store.emitEvent(
            'deep_dark_avoid',
            dd.level === 'warden'
              ? '前方有监守者！我已蹲下潜行悄悄撤离，千万别发出声音！'
              : `检测到深暗之域（${dd.reason}），我已潜行停工绕路避险！`,
          );
        }
        return true;
      }
      if (this._deepDarkSneakUntil > 0 && now > this._deepDarkSneakUntil) {
        this._deepDarkSneakUntil = 0;
        try { bot.setControlState('sneak', false); } catch {}
      }
    }

    // 3. Creeper dodge + offhand shield block (<6.5m flee, <4.5m or swelling raise shield)
    let nearestCreeper = null;
    let creeperDist = Infinity;
    for (const ent of Object.values(bot.entities || {})) {
      if (!ent || !ent.position || ent.name !== 'creeper') continue;
      const d = ent.position.distanceTo(pos);
      if (d < creeperDist) {
        creeperDist = d;
        nearestCreeper = ent;
      }
    }
    if (nearestCreeper && creeperDist < 6.5 && now - this._lastCreeperDodgeAt > 900) {
      this._lastCreeperDodgeAt = now;
      this.store.recordReflex('creeperDodges', '躲避苦力怕');
      try { bot.pvp?.stop(); } catch {}
      const away = pos.minus(nearestCreeper.position);
      const len = Math.max(0.01, Math.hypot(away.x, away.z));
      const dest = new Vec3(
        Math.round(pos.x + (away.x / len) * 9),
        Math.round(pos.y),
        Math.round(pos.z + (away.z / len) * 9),
      );
      bot.pathfinder?.setGoal(new goals.GoalNear(dest.x, dest.y, dest.z, 2));

      if (creeperDist < 4.5 || this._isCreeperSwelling(nearestCreeper)) {
        const shield = bot.inventory?.items().find((it) => it.name === 'shield')
          || (bot.inventory?.slots?.[45]?.name === 'shield' ? bot.inventory.slots[45] : null);
        if (shield) {
          this._shieldActive = true;
          this._shieldUntil = now + 1800;
          bot.lookAt(nearestCreeper.position.offset(0, 1.0, 0), true)
            .then(() => bot.equip(shield, 'off-hand'))
            .then(() => bot.activateItem(true))
            .catch(() => {
              this._shieldActive = false;
            });
        }
        this.store.emitEvent('creeper_dodge', '苦力怕贴脸啦！举盾后撤！');
      }
      return true;
    }

    // 4. Low-HP (<=8) retreat + eat best food + shield
    if ((bot.health ?? 20) <= 8) {
      const threat = Object.values(bot.entities || {}).find(
        (e) => e && e.position && HOSTILE_NAMES.has(e.name || '') && e.position.distanceTo(pos) < 10,
      );
      if (threat && now - this._lastRetreatAt > 10000) {
        this._lastRetreatAt = now;
        try { bot.pvp?.stop(); } catch {}
        const ownerInfo = this.store.findOwnerEntity(bot);
        if (ownerInfo && pos.distanceTo(ownerInfo.entity.position) > 5) {
          const op = ownerInfo.entity.position;
          bot.pathfinder?.setGoal(new goals.GoalNear(op.x, op.y, op.z, 2.5));
        } else {
          const away = pos.minus(threat.position);
          const len = Math.max(0.01, Math.hypot(away.x, away.z));
          bot.pathfinder?.setGoal(new goals.GoalNear(pos.x + (away.x / len) * 10, pos.y, pos.z + (away.z / len) * 10, 2));
        }
        this.store.recordReflex('', '残血撤退补给');
        this.store.emitEvent('retreat', `血量告急（${Math.round(bot.health)}HP），先拉扯回血！`);
        this._tryEatBestFood(bot).catch(() => {});
        return true;
      }
      if ((bot.food ?? 20) < 20) {
        this._tryEatBestFood(bot).catch(() => {});
      }
    }

    // 5. Unstuck watchdog (only while actively pathing / performing task)
    const isMoving = Boolean(bot.pathfinder?.isMoving?.()) || Boolean(this.store.activeTask && this.store.activeTask.name !== 'fish');
    if (isMoving) {
      if (!this._lastPos || this._lastPos.distanceTo(pos) >= 0.35) {
        this._lastPos = pos.clone();
        this._stuckSince = now;
        this._stuckCycle = 0;
      } else if (now - this._stuckSince > 6000) {
        this._stuckSince = now;
        this._stuckCycle += 1;
        this.store.recordReflex('unstucks', '脱困重试');
        if (this._stuckCycle === 1) {
          bot.setControlState('jump', true);
          bot.setControlState(Math.random() < 0.5 ? 'left' : 'right', true);
          setTimeout(() => {
            try {
              bot.setControlState('jump', false);
              bot.setControlState('left', false);
              bot.setControlState('right', false);
            } catch {}
          }, 420);
        } else if (this._stuckCycle === 2) {
          try {
            const mv = bot.pathfinder?.movements;
            if (mv) mv.canDig = true;
          } catch {}
        } else {
          this.store.emitEvent('stuck_alert', '哎呀我好像被卡住啦，可能需要帮我清下脚边方块或传我过去！');
          this._stuckCycle = 0;
        }
        return true;
      }
    } else {
      this._lastPos = pos.clone();
      this._stuckSince = now;
      this._stuckCycle = 0;
    }

    // 6. Auto-collect nearby dropped items (<6m) when idle or following and inventory has room
    const emptySlots = bot.inventory?.emptySlotCount?.() ?? 0;
    if (emptySlots > 0 && (!this.store.activeTask || this.store.activeTask.name === 'follow') && !bot.pvp?.target) {
      let nearestItem = null;
      let itemDist = 6.0;
      for (const ent of Object.values(bot.entities || {})) {
        if (!ent || !ent.position || ent.name !== 'item') continue;
        const d = ent.position.distanceTo(pos);
        if (d < itemDist && d > 1.2) {
          itemDist = d;
          nearestItem = ent;
        }
      }
      if (nearestItem) {
        this.store.recordReflex('itemsCollected', '捡取掉落物');
        bot.pathfinder?.setGoal(new goals.GoalNear(nearestItem.position.x, nearestItem.position.y, nearestItem.position.z, 0.8));
        return false;
      }
    }

    // 7. Elbow room: step back politely if owner stares right in bot's face (<1.3m)
    if (!this.store.activeTask && !bot.pvp?.target) {
      const ownerInfo = this.store.findOwnerEntity(bot);
      if (ownerInfo) {
        const d = ownerInfo.entity.position.distanceTo(pos);
        if (d < 1.3) {
          const away = pos.minus(ownerInfo.entity.position);
          const len = Math.max(0.01, Math.hypot(away.x, away.z));
          bot.pathfinder?.setGoal(new goals.GoalNear(pos.x + (away.x / len) * 1.8, pos.y, pos.z + (away.z / len) * 1.8, 0.5));
        }
      }
    }

    return false;
  }
}
