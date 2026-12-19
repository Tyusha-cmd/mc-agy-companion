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

const PREFERRED_FOODS = [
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
  } catch {}
  return mv;
}

export class SurvivalReflex {
  constructor(getBot, store, getBuilder) {
    this.getBot = getBot;
    this.store = store;
    this.getBuilder = getBuilder;
    this._shieldActive = false;
    this._shieldUntil = 0;
    this._lastPos = null;
    this._stuckSince = 0;
    this._stuckCycle = 0;
    this._lastRetreatAt = 0;
    this._lastPiglinWarnAt = 0;
    this._lastLavaEscapeAt = 0;
    this._lastCreeperDodgeAt = 0;
    this._lastEatAt = 0;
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
      const item = inv.find((it) => it.name === fname);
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
            .then(() => bot.look(bot.entity.yaw, Math.PI / 2, true))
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
