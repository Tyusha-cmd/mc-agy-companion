// All-Mob PvE Combat Engine (v4.2) — 0 AGY quota, 20 TPS pure-JS tactical combat.
// Adapted from sefirosweb/minecraftHawkEye (parabolic ballistic aim with gravity/drag + velocity lead)
// and nxg-org/mineflayer-custom-pvp (1.9+ cooldown, jump-crit 1.5x, W-Tap sprint reset, shield/axe break).

import pkgPathfinder from 'mineflayer-pathfinder';
import { Vec3 } from 'vec3';
import { equipBestWeapon } from './equip.js';

const { goals } = pkgPathfinder;

export const WEAPON_COOLDOWN_MS = {
  sword: 625,
  axe: 1050,
  trident: 900,
  mace: 1650,
  default: 600,
};

export const MOB_TACTICS = {
  // Never engage — defer to Deep Dark stealth retreat
  warden: { tactic: 'evade_stealth', priority: 0, neutral: false, bowAllowed: false },

  // Bosses
  ender_dragon: { tactic: 'boss_assist', priority: 99, neutral: false, bowAllowed: true },
  wither: { tactic: 'boss_assist', priority: 99, neutral: false, bowAllowed: true },

  // Special mechanic mobs
  creaking: { tactic: 'destroy_creaking_heart', priority: 100, neutral: false, bowAllowed: false },
  breeze: { tactic: 'melee_only_breeze', priority: 81, neutral: false, bowAllowed: false }, // immune to arrows!
  ghast: { tactic: 'fireball_deflect_bow', priority: 84, neutral: false, bowAllowed: true },
  shulker: { tactic: 'shulker_deflect_rush', priority: 79, neutral: false, bowAllowed: true },
  enderman: { tactic: 'enderman_safe', priority: 70, neutral: true, bowAllowed: false },

  // High-priority casters / summoners / ambushers
  evoker: { tactic: 'priority_interrupt', priority: 98, neutral: false, bowAllowed: true },
  illusioner: { tactic: 'priority_interrupt', priority: 98, neutral: false, bowAllowed: true },
  vex: { tactic: 'agile_sweep', priority: 95, neutral: false, bowAllowed: false },
  witch: { tactic: 'burst_rush_milk', priority: 92, neutral: false, bowAllowed: true },
  creeper: { tactic: 'creeper_kite', priority: 90, neutral: false, bowAllowed: true },

  // Heavy melee (axes disable shields!)
  vindicator: { tactic: 'heavy_kite', priority: 86, neutral: false, bowAllowed: true },
  piglin_brute: { tactic: 'heavy_kite', priority: 86, neutral: false, bowAllowed: true },
  ravager: { tactic: 'ravager_bow_kite', priority: 83, neutral: false, bowAllowed: true },
  wither_skeleton: { tactic: 'wither_kite_milk', priority: 84, neutral: false, bowAllowed: true },
  hoglin: { tactic: 'knockback_kite', priority: 74, neutral: false, bowAllowed: true },
  zoglin: { tactic: 'knockback_kite', priority: 74, neutral: false, bowAllowed: true },

  // Ranged attackers
  blaze: { tactic: 'blaze_fire_shield', priority: 82, neutral: false, bowAllowed: true },
  skeleton: { tactic: 'ranged_strafe_shield', priority: 80, neutral: false, bowAllowed: true },
  stray: { tactic: 'ranged_strafe_shield', priority: 80, neutral: false, bowAllowed: true },
  bogged: { tactic: 'ranged_strafe_shield', priority: 80, neutral: false, bowAllowed: true },
  parched: { tactic: 'ranged_strafe_shield', priority: 80, neutral: false, bowAllowed: true },
  pillager: { tactic: 'ranged_strafe_shield', priority: 80, neutral: false, bowAllowed: true },
  phantom: { tactic: 'anti_air_bow_shield', priority: 76, neutral: false, bowAllowed: true },

  // Aquatic / climbing / agile
  guardian: { tactic: 'guardian_beam_rush', priority: 78, neutral: false, bowAllowed: false },
  elder_guardian: { tactic: 'guardian_beam_rush', priority: 78, neutral: false, bowAllowed: false },
  drowned: { tactic: 'drowned_adaptive', priority: 72, neutral: false, bowAllowed: true },
  cave_spider: { tactic: 'spider_kite', priority: 85, neutral: false, bowAllowed: true },
  spider: { tactic: 'spider_kite', priority: 62, neutral: false, bowAllowed: true },

  // Standard / neutral melee
  zombie: { tactic: 'standard_crit', priority: 52, neutral: false, bowAllowed: true },
  husk: { tactic: 'standard_crit', priority: 52, neutral: false, bowAllowed: true },
  zombie_villager: { tactic: 'standard_crit', priority: 52, neutral: false, bowAllowed: true },
  zombified_piglin: { tactic: 'standard_crit', priority: 48, neutral: true, bowAllowed: true },
  piglin: { tactic: 'standard_crit', priority: 55, neutral: true, bowAllowed: true },
  slime: { tactic: 'standard_crit', priority: 45, neutral: false, bowAllowed: true },
  magma_cube: { tactic: 'standard_crit', priority: 54, neutral: false, bowAllowed: true },
  silverfish: { tactic: 'standard_crit', priority: 50, neutral: false, bowAllowed: false },
  endermite: { tactic: 'standard_crit', priority: 50, neutral: false, bowAllowed: false },
};

export const ALL_HOSTILE_NAMES = new Set(Object.keys(MOB_TACTICS).filter((k) => k !== 'warden'));

export function getMobTactic(mobName, ctx = {}) {
  const key = String(mobName || '').toLowerCase().replace(/^minecraft:/, '');
  const base = MOB_TACTICS[key];
  if (!base) {
    return { name: key, tactic: 'standard_crit', priority: 40, neutral: false, bowAllowed: true };
  }
  const style = String(ctx.combatStyle || 'auto');
  const allowBow = style === 'melee' ? false : base.bowAllowed;
  return { name: key, ...base, bowAllowed: allowBow };
}

/**
 * Iterative parabolic ballistic solver (adapted from minecraftHawkEye):
 * gravity = 0.05 blocks/tick^2, air drag = 0.99/tick, up to 3 iterations of velocity lead prediction.
 */
export function solveBallisticAim(shooterPos, targetPos, targetVel = { x: 0, y: 0, z: 0 }, speed = 3.0) {
  const sx = Number(shooterPos.x || 0);
  const sy = Number(shooterPos.y || 0) + 1.62;
  const sz = Number(shooterPos.z || 0);
  const vx = Number(targetVel?.x || 0);
  const vy = Number(targetVel?.y || 0);
  const vz = Number(targetVel?.z || 0);
  const g = 0.05;
  const drag = 0.99;

  let t = Math.max(1, Math.hypot((targetPos.x || 0) - sx, (targetPos.z || 0) - sz) / Math.max(0.5, speed));
  let aimX = Number(targetPos.x || 0);
  let aimY = Number(targetPos.y || 0) + 1.0;
  let aimZ = Number(targetPos.z || 0);
  let reachable = true;
  let pitch = 0;
  let yaw = 0;

  for (let i = 0; i < 3; i++) {
    aimX = Number(targetPos.x || 0) + vx * t;
    aimY = Number(targetPos.y || 0) + 1.0 + vy * t;
    aimZ = Number(targetPos.z || 0) + vz * t;

    const dx = aimX - sx;
    const dy = aimY - sy;
    const dz = aimZ - sz;
    const horiz = Math.max(0.01, Math.hypot(dx, dz));
    const vEff = speed * Math.pow(drag, Math.min(t, 40) * 0.5);
    const v2 = vEff * vEff;
    const disc = v2 * v2 - g * (g * horiz * horiz + 2 * dy * v2);

    if (disc < 0) {
      reachable = false;
      pitch = Math.PI / 4;
    } else {
      reachable = true;
      // Low-arc direct shot for fast PvE hits
      pitch = Math.atan((v2 - Math.sqrt(disc)) / (g * horiz));
    }
    yaw = Math.atan2(-dx, -dz);
    const cosP = Math.max(0.2, Math.cos(pitch));
    t = Math.min(60, horiz / Math.max(0.25, vEff * cosP));
  }

  return { yaw, pitch, flightTicks: Math.round(t * 10) / 10, reachable };
}

function weaponCooldownMs(item) {
  const name = String(item?.name || '').toLowerCase();
  if (name.endsWith('_sword')) return WEAPON_COOLDOWN_MS.sword;
  if (name.endsWith('_axe')) return WEAPON_COOLDOWN_MS.axe;
  if (name === 'trident') return WEAPON_COOLDOWN_MS.trident;
  if (name === 'mace') return WEAPON_COOLDOWN_MS.mace;
  return WEAPON_COOLDOWN_MS.default;
}

const DEFAULT_EFFECT_IDS = {
  miningfatigue: 3,
  fireresistance: 11,
  weakness: 17,
  poison: 18,
  wither: 19,
  darkness: 32,
};

function hasEffect(bot, nameOrId) {
  try {
    const effects = bot.entity?.effects || {};
    if (typeof nameOrId === 'number') return Boolean(effects[nameOrId]);
    const key = String(nameOrId || '').toLowerCase().replace(/[^a-z]/g, '');
    const entry = bot.registry?.effectsArray?.find?.((e) => String(e.name || '').toLowerCase().replace(/[^a-z]/g, '') === key);
    const id = entry?.id ?? DEFAULT_EFFECT_IDS[key];
    return id !== undefined ? Boolean(effects[id]) : false;
  } catch {
    return false;
  }
}

const ROOF_BLOCKS = ['cobblestone', 'dirt', 'netherrack', 'deepslate', 'oak_planks', 'cobbled_deepslate'];
const AXE_PRIORITY = ['netherite_axe', 'diamond_axe', 'iron_axe', 'stone_axe', 'golden_axe', 'wooden_axe'];

export function canBuildEndermanRoof(bot, pos) {
  if (!bot || !pos) return null;
  const overhead = bot.blockAt?.(pos.offset(0, 2, 0));
  if (!overhead || (overhead.name !== 'air' && overhead.name !== 'cave_air' && overhead.name !== 'void_air')) {
    return null;
  }
  const blockItem = (bot.inventory?.items?.() || []).find((it) => ROOF_BLOCKS.includes(it.name) && it.count > 0);
  if (!blockItem) return null;
  const offsets = [
    new Vec3(0, 1, 0),
    new Vec3(1, 0, 0),
    new Vec3(-1, 0, 0),
    new Vec3(0, 0, 1),
    new Vec3(0, 0, -1),
  ];
  for (const off of offsets) {
    const refPos = pos.offset(0, 2, 0).plus(off);
    const refBlk = bot.blockAt?.(refPos);
    if (refBlk && refBlk.name !== 'air' && refBlk.name !== 'cave_air' && refBlk.name !== 'water' && refBlk.name !== 'lava') {
      return { item: blockItem, refBlock: refBlk, faceVec: off.scaled(-1) };
    }
  }
  return null;
}

export class CombatEngine {
  constructor(getBot, store) {
    this.getBot = getBot;
    this.store = store;
    this._lastAttackAt = 0;
    this._lastBowAt = 0;
    this._lastConsumableAt = 0;
    this._lastStrafeFlipAt = 0;
    this._strafeDir = 1;
    this._bowDrawingUntil = 0;
    this._bowDrawStartedAt = 0;
    this._bowTargetId = null;
    this._pendingCrit = null;
    this._lastRoofAt = 0;
    this._shieldUntil = 0;
    this._activeTargetId = null;
    this._activeTargetName = '';
    this._lastKillCheckIds = new Map();
    this._lastHeartScanAt = 0;
    this._cachedHeartPos = null;
    // v6.0: Bloodhound-style damage attribution (entityId -> { at, victim, name })
    this.recentAggressors = new Map();
  }

  recordEntityHurt(hurtEntity, bot) {
    if (!hurtEntity || !hurtEntity.position || !bot) return;
    const ownerLower = String(this.store?.config?.owner || '').toLowerCase();
    const isBot = hurtEntity === bot.entity || hurtEntity.id === bot.entity?.id;
    const isOwner = Boolean(ownerLower && hurtEntity.type === 'player' && String(hurtEntity.username || '').toLowerCase() === ownerLower);
    if (!isBot && !isOwner) return;

    const now = Date.now();
    // Prune stale entries (>8s)
    for (const [id, info] of this.recentAggressors.entries()) {
      if (now - info.at > 8000) this.recentAggressors.delete(id);
    }

    // Find closest hostile mob OR projectile shooter within 16m of victim
    const hp = hurtEntity.position;
    let bestAttacker = null;
    let bestDist = 18;
    for (const ent of Object.values(bot.entities || {})) {
      if (!ent || !ent.position || ent === bot.entity || ent === hurtEntity) continue;
      const nm = String(ent.name || '').toLowerCase();
      if (!ALL_HOSTILE_NAMES.has(nm)) continue;
      const d = ent.position.distanceTo(hp);
      if (d < bestDist) {
        bestDist = d;
        bestAttacker = ent;
      }
    }
    if (bestAttacker) {
      const aname = String(bestAttacker.name || 'hostile').toLowerCase();
      this.recentAggressors.set(bestAttacker.id, { at: now, victim: isOwner ? 'owner' : 'bot', name: aname });
      if (this.store?.combatStats) {
        this.store.combatStats.lastAttacker = aname;
      }
    }
  }

  _countArrows(bot) {
    let total = 0;
    for (const it of bot.inventory?.items?.() || []) {
      if (it.name === 'arrow' || it.name === 'spectral_arrow' || it.name === 'tipped_arrow') {
        total += Number(it.count || 0);
      }
    }
    return total;
  }

  _findItem(bot, names) {
    const items = bot.inventory?.items?.() || [];
    for (const n of names) {
      const hit = items.find((it) => it.name === n && it.count > 0);
      if (hit) return hit;
    }
    return null;
  }

  _ensureOffhandTotemIfLow(bot) {
    if ((bot.health ?? 20) > 9) return false;
    const offhand = bot.inventory?.slots?.[45];
    if (offhand?.name === 'totem_of_undying') return false;
    const totem = this._findItem(bot, ['totem_of_undying']);
    if (!totem) return false;
    bot.equip(totem, 'off-hand').catch(() => {});
    this.store.recordCombat?.('totemSwaps', '自动切不死图腾');
    this.store.emitEvent?.('totem_saved', '血量危险！已立刻把不死图腾切到副手保命！');
    return true;
  }

  _tryCombatConsumables(bot, tacticName) {
    const now = Date.now();
    if (now - this._lastConsumableAt < 2800) return false;

    // 1. Milk on Poison, Wither, Mining Fatigue, Weakness (resolved dynamically via registry)
    const badEffect = hasEffect(bot, 'poison') || hasEffect(bot, 'wither') || hasEffect(bot, 'miningfatigue') || hasEffect(bot, 'weakness');
    if (badEffect) {
      const milk = this._findItem(bot, ['milk_bucket']);
      if (milk) {
        this._lastConsumableAt = now;
        bot.equip(milk, 'hand').then(() => bot.consume?.()).catch(() => {});
        return true;
      }
    }

    // 2. Fire resistance potion vs Blaze or burning
    if ((tacticName === 'blaze_fire_shield' || bot.entity?.isOnFire) && !hasEffect(bot, 'fireresistance')) {
      const pot = (bot.inventory?.items?.() || []).find((it) =>
        it.name === 'potion' && JSON.stringify(it.nbt || '').toLowerCase().includes('fire_resistance')
      );
      if (pot) {
        this._lastConsumableAt = now;
        bot.equip(pot, 'hand').then(() => bot.consume?.()).catch(() => {});
        return true;
      }
    }

    // 3. Golden apple at HP <= 10
    if ((bot.health ?? 20) <= 10) {
      const gapple = this._findItem(bot, ['enchanted_golden_apple', 'golden_apple']);
      if (gapple) {
        this._lastConsumableAt = now;
        bot.equip(gapple, 'hand').then(() => bot.consume?.()).catch(() => {});
        return true;
      }
    }
    return false;
  }

  _deflectIncomingProjectiles(bot, pos) {
    for (const ent of Object.values(bot.entities || {})) {
      if (!ent || !ent.position) continue;
      const nm = String(ent.name || '').toLowerCase();
      if (nm !== 'fireball' && nm !== 'large_fireball' && nm !== 'shulker_bullet') continue;
      const d = ent.position.distanceTo(pos);
      if (d <= 4.8) {
        bot.lookAt?.(ent.position, true)?.catch?.(() => {});
        try { bot.attack(ent); } catch {}
        this.store.recordCombat?.('fireballsDeflected', nm === 'shulker_bullet' ? '打碎潜影贝追踪弹' : '反弹恶魂火球');
        if (nm !== 'shulker_bullet') {
          this.store.emitEvent?.('fireball_deflect', '反手把恶魂火球弹回去啦！');
        }
        return true;
      }
    }
    return false;
  }

  _handleCreakingHeart(bot, pos) {
    const now = Date.now();
    if (!this._cachedHeartPos || now - this._lastHeartScanAt > 3000) {
      this._lastHeartScanAt = now;
      const heartBlk = bot.findBlock?.({
        point: pos,
        matching: (b) => b && String(b.name || '').replace(/^minecraft:/, '') === 'creaking_heart',
        maxDistance: 32,
      });
      this._cachedHeartPos = heartBlk ? heartBlk.position.clone() : null;
    }
    if (!this._cachedHeartPos) return false;
    const heart = bot.blockAt?.(this._cachedHeartPos);
    if (!heart || String(heart.name || '').replace(/^minecraft:/, '') !== 'creaking_heart') {
      this._cachedHeartPos = null;
      return false;
    }
    const dist = bot.entity.position.distanceTo(this._cachedHeartPos);
    if (dist > 4.2) {
      bot.pathfinder?.setGoal?.(new goals.GoalNear(this._cachedHeartPos.x, this._cachedHeartPos.y, this._cachedHeartPos.z, 2.5));
    } else {
      const axe = this._findItem(bot, ['netherite_axe', 'diamond_axe', 'iron_axe', 'stone_axe', 'wooden_axe']);
      if (axe) bot.equip(axe, 'hand').catch(() => {});
      bot.dig?.(heart).then(() => {
        this._cachedHeartPos = null;
        this.store.emitEvent?.('creaking_heart', '嘎吱怪免疫伤害，我已经拆掉它的核心方块啦！');
      }).catch(() => {});
    }
    return true;
  }

  _trackKills(bot) {
    if (!this._lastKillCheckIds.size) return;
    for (const [id, name] of [...this._lastKillCheckIds.entries()]) {
      if (!bot.entities?.[id]) {
        this._lastKillCheckIds.delete(id);
        this.store.recordCombat?.('kills', `击杀 ${name}`);
        this.store.emitEvent?.('combat_kill', `解决掉一只 ${name}！`);
      }
    }
  }

  _isTargetShielding(target) {
    if (!target) return false;
    try {
      const heldName = String(target.heldItem?.name || '').toLowerCase();
      const offName = String(target.equipment?.[1]?.name || '').toLowerCase();
      const metaActive = target.metadata?.[8];
      if ((heldName === 'shield' || offName === 'shield') && (metaActive === 1 || metaActive === 3 || metaActive === true || target.isUsingItem)) {
        return true;
      }
      if (target.isShielding === true) return true;
    } catch {}
    return false;
  }

  _tryBuildEndermanRoof(bot, pos, now) {
    if (now - this._lastRoofAt < 8000) return false;
    const plan = canBuildEndermanRoof(bot, pos);
    if (!plan) return false;
    this._lastRoofAt = now;
    try {
      Promise.resolve(bot.equip?.(plan.item, 'hand'))
        .then(() => bot.placeBlock?.(plan.refBlock, plan.faceVec))
        .then(() => {
          this.store.emitEvent?.('enderman_roof', '搭好两格安全棚，末影人打不到我啦！');
        })
        .catch(() => {});
      return true;
    } catch {
      return false;
    }
  }

  _tickBowDraw(bot, now) {
    if (!this._bowDrawingUntil) return false;
    if (now < this._bowDrawingUntil) {
      const tgt = this._bowTargetId != null ? bot.entities?.[this._bowTargetId] : null;
      if (tgt && tgt.position) {
        const aim = solveBallisticAim(bot.entity.position, tgt.position, tgt.velocity || { x: 0, y: 0, z: 0 }, 3.0);
        if (aim.reachable) {
          try { bot.look?.(aim.yaw, aim.pitch, true)?.catch?.(() => {}); } catch {}
        }
      }
      return true;
    }
    this._bowDrawingUntil = 0;
    this._bowDrawStartedAt = 0;
    this._bowTargetId = null;
    try { bot.deactivateItem?.(); } catch {}
    return false;
  }

  _tickPendingCrit(bot, now) {
    if (!this._pendingCrit) return false;
    const target = bot.entities?.[this._pendingCrit.targetId];
    const pos = bot.entity.position;
    if (!target || !target.position || target.position.distanceTo(pos) > 4.2) {
      this._pendingCrit = null;
      try { bot.setControlState('jump', false); } catch {}
      return false;
    }
    const onGround = Boolean(bot.entity.onGround);
    const vy = Number(bot.entity.velocity?.y ?? 0);
    const isFallingEdge = !onGround && vy < -0.04;
    const timedOut = now - this._pendingCrit.startedAt > 520;
    if (!isFallingEdge && !timedOut) {
      try { bot.lookAt?.(target.position.offset(0, 1.0, 0), true)?.catch?.(() => {}); } catch {}
      return true;
    }
    this._pendingCrit = null;
    try { bot.setControlState('jump', false); } catch {}
    try { bot.lookAt?.(target.position.offset(0, 1.0, 0), true)?.catch?.(() => {}); } catch {}
    try { bot.setControlState('sprint', true); } catch {}
    try { bot.attack(target); } catch {}
    this._lastAttackAt = now;
    setTimeout(() => { try { bot.setControlState('sprint', false); } catch {} }, 75);
    if (isFallingEdge) {
      this.store.recordCombat?.('crits', '下落帧跳劈暴击');
    }
    this._lastKillCheckIds.set(target.id, target.name || 'mob');
    if (this._lastKillCheckIds.size > 8) {
      const oldest = this._lastKillCheckIds.keys().next().value;
      this._lastKillCheckIds.delete(oldest);
    }
    return true;
  }

  _releaseControlsIfIdle(bot) {
    const now = Date.now();
    if (this._bowDrawingUntil && now >= this._bowDrawingUntil) {
      this._bowDrawingUntil = 0;
      this._bowDrawStartedAt = 0;
      this._bowTargetId = null;
      try { bot.deactivateItem?.(); } catch {}
    }
    if (this._shieldUntil && now > this._shieldUntil) {
      this._shieldUntil = 0;
      try { bot.deactivateItem?.(); } catch {}
    }
  }

  _performBowShot(bot, target) {
    const bow = this._findItem(bot, ['bow', 'crossbow']);
    if (!bow || this._countArrows(bot) <= 0) return false;
    const now = Date.now();
    if (now - this._lastBowAt < 1250) return true;
    this._lastBowAt = now;
    const aim = solveBallisticAim(bot.entity.position, target.position, target.velocity || { x: 0, y: 0, z: 0 }, 3.0);
    if (!aim.reachable) return false;
    bot.equip(bow, 'hand').catch(() => {});
    bot.look?.(aim.yaw, aim.pitch, true)?.catch?.(() => {});
    try {
      bot.activateItem?.(false);
      this._bowTargetId = target.id ?? null;
      this._bowDrawStartedAt = now;
      this._bowDrawingUntil = now + 1050;
      this.store.recordCombat?.('bowShots', '满蓄力弹道弓箭');
    } catch {}
    return true;
  }

  _performMeleeStrike(bot, target, tactic, now) {
    const held = bot.heldItem || bot.inventory?.slots?.[bot.quickBarSlot + 36] || null;
    const cd = weaponCooldownMs(held);
    if (now - this._lastAttackAt < cd) return false;

    const aimPos = tactic.tactic === 'enderman_safe'
      ? target.position.offset(0, 0.4, 0)
      : target.position.offset(0, 1.0, 0);
    bot.lookAt?.(aimPos, true)?.catch?.(() => {});

    // Axe shield-break: switch to axe when enemy raises a shield
    if (this._isTargetShielding(target)) {
      const axe = this._findItem(bot, AXE_PRIORITY);
      if (axe) {
        bot.equip?.(axe, 'hand')?.catch?.(() => {});
        this.store.recordCombat?.('shieldBreaks', '斧头破盾');
        this.store.emitEvent?.('shield_break', '对方举盾了，切斧头破盾！');
      }
    }

    // True 2-phase Jump-Crit: initiate jump on ground, swing on falling-edge tick (vy < -0.04)
    const onGround = Boolean(bot.entity.onGround);
    const vy = Number(bot.entity.velocity?.y ?? 0);
    const canCrit = !onGround && vy < -0.04;
    if (onGround && tactic.tactic !== 'creeper_kite' && tactic.tactic !== 'heavy_kite') {
      try { bot.setControlState('jump', true); } catch {}
      this._pendingCrit = { targetId: target.id, startedAt: now };
      return false;
    }

    // W-Tap sprint reset for max knockback
    try { bot.setControlState('sprint', true); } catch {}
    try { bot.attack(target); } catch {}
    this._lastAttackAt = now;
    setTimeout(() => { try { bot.setControlState('sprint', false); } catch {} }, 75);

    if (canCrit) {
      this.store.recordCombat?.('crits', '下落帧跳劈暴击');
    }
    this._lastKillCheckIds.set(target.id, target.name || tactic.name);
    if (this._lastKillCheckIds.size > 8) {
      const oldest = this._lastKillCheckIds.keys().next().value;
      this._lastKillCheckIds.delete(oldest);
    }
    return true;
  }

  _kiteAway(bot, pos, threatPos, distBlocks = 8) {
    const away = pos.minus(threatPos);
    const len = Math.max(0.01, Math.hypot(away.x, away.z));
    const dest = new Vec3(
      Math.round(pos.x + (away.x / len) * distBlocks),
      Math.round(pos.y),
      Math.round(pos.z + (away.z / len) * distBlocks),
    );
    bot.pathfinder?.setGoal?.(new goals.GoalNear(dest.x, dest.y, dest.z, 2));
  }

  _strafeAndShield(bot, target, now) {
    if (now - this._lastStrafeFlipAt > 1200) {
      this._lastStrafeFlipAt = now;
      this._strafeDir = -this._strafeDir;
    }
    try {
      bot.setControlState('left', this._strafeDir > 0);
      bot.setControlState('right', this._strafeDir < 0);
    } catch {}
    const shield = this._findItem(bot, ['shield']) || (bot.inventory?.slots?.[45]?.name === 'shield' ? bot.inventory.slots[45] : null);
    if (shield) {
      this._shieldUntil = now + 900;
      bot.equip(shield, 'off-hand').then(() => bot.activateItem?.(true)).catch(() => {});
    }
    bot.lookAt?.(target.position.offset(0, 1.2, 0), true)?.catch?.(() => {});
  }

  /**
   * Main tactical combat tick (0 LLM calls). Returns true if actively handling a threat.
   */
  tick({ forceEngage = false, scanRange = 12, anchorPos = null } = {}) {
    const bot = this.getBot();
    if (!bot || !bot.entity || !this.store.connected) return false;
    this._releaseControlsIfIdle(bot);
    this._trackKills(bot);

    if (bot.isSleeping || this.store.inDeepDark) return false;
    if (!forceEngage && !this.store.config.guardEnabled) return false;

    const pos = bot.entity.position;
    const now = Date.now();
    const anchor = anchorPos || pos;

    // Maintain full-charge bow tracking & pending falling-edge jump-crit first!
    if (this._tickBowDraw(bot, now)) return true;
    if (this._tickPendingCrit(bot, now)) return true;

    // Always prioritize totem & deflecting incoming fireballs / shulker bullets!
    this._ensureOffhandTotemIfLow(bot);
    if (this._deflectIncomingProjectiles(bot, pos)) return true;

    // Gather & prioritize nearby hostile entities (never Warden!)
    const combatStyle = this.store.combatStyle || 'auto';
    const threats = [];
    let nearbyCrowd = 0;
    for (const ent of Object.values(bot.entities || {})) {
      if (!ent || !ent.position) continue;
      const nm = String(ent.name || '').toLowerCase();
      if (!ALL_HOSTILE_NAMES.has(nm)) continue;
      const tactic = getMobTactic(nm, { combatStyle });
      if (tactic.tactic === 'evade_stealth') continue;
      if (tactic.neutral && ent.id !== this._activeTargetId && ent.position.distanceTo(pos) > 3.2) continue;

      const dAnchor = ent.position.distanceTo(anchor);
      const dBot = ent.position.distanceTo(pos);
      if (dAnchor > scanRange && dBot > 9) continue;
      if (dBot <= 5.5) nearbyCrowd += 1;
      const agg = this.recentAggressors.get(ent.id);
      const bloodhoundBoost = agg && (now - agg.at <= 8000) ? 35 : 0;
      threats.push({ ent, tactic, dBot, score: tactic.priority + bloodhoundBoost - dBot * 2 });
    }

    if (!threats.length) {
      this._activeTargetId = null;
      this._activeTargetName = '';
      try {
        bot.setControlState('left', false);
        bot.setControlState('right', false);
      } catch {}
      if (this.store.combatStats) {
        this.store.combatStats.activeTactic = '';
        this.store.combatStats.targetName = '';
      }
      return false;
    }

    threats.sort((a, b) => b.score - a.score);
    const chosen = threats[0];
    const target = chosen.ent;
    const tactic = chosen.tactic;
    const dist = chosen.dBot;
    this._activeTargetId = target.id;
    this._activeTargetName = tactic.name;
    if (this.store.combatStats) {
      this.store.combatStats.activeTactic = tactic.tactic;
      this.store.combatStats.targetName = tactic.name;
    }

    this._tryCombatConsumables(bot, tactic.tactic);

    // Special case: Creaking is immune to direct hits -> break Creaking Heart block!
    if (tactic.tactic === 'destroy_creaking_heart') {
      if (this._handleCreakingHeart(bot, pos)) return true;
    }

    // Special case: Enderman -> build 2-block safety roof overhead when blocks available
    if (tactic.tactic === 'enderman_safe') {
      this._tryBuildEndermanRoof(bot, pos, now);
    }

    // Anti-surround crowd control: >=3 hostiles within 5.5m -> kite backward first!
    if (nearbyCrowd >= 3 && dist < 4.5) {
      this._kiteAway(bot, pos, target.position, 6);
      if (dist <= 3.6) {
        this._performMeleeStrike(bot, target, tactic, now);
      }
      return true;
    }

    // Breeze is arrow-immune -> NEVER fire bow! Always rush melee jump-crit.
    const wantBow =
      tactic.bowAllowed &&
      this._countArrows(bot) > 0 &&
      Boolean(this._findItem(bot, ['bow', 'crossbow'])) &&
      (
        combatStyle === 'ranged' ||
        tactic.tactic === 'boss_assist' ||
        tactic.tactic === 'fireball_deflect_bow' ||
        tactic.tactic === 'ravager_bow_kite' ||
        (tactic.tactic === 'creeper_kite' && dist > 4.5) ||
        (tactic.tactic === 'anti_air_bow_shield' && dist > 3.5) ||
        (tactic.tactic === 'heavy_kite' && dist > 4.8) ||
        (tactic.tactic === 'ranged_strafe_shield' && dist > 9.5)
      );

    if (wantBow) {
      if (dist < 6.5) this._kiteAway(bot, pos, target.position, 8);
      this._performBowShot(bot, target);
      return true;
    }

    // Ranged enemy strafing + shield while closing distance
    if ((tactic.tactic === 'ranged_strafe_shield' || tactic.tactic === 'blaze_fire_shield') && dist > 3.8 && dist <= 12) {
      this._strafeAndShield(bot, target, now);
      bot.pathfinder?.setGoal?.(new goals.GoalNear(target.position.x, target.position.y, target.position.z, 2.6));
      return true;
    }

    // Heavy kite / Wither kite / Creeper melee hit-and-run
    if (tactic.tactic === 'heavy_kite' && (bot.health ?? 20) <= 12 && dist < 6) {
      this._kiteAway(bot, pos, target.position, 9);
      return true;
    }

    if (dist <= 3.6) {
      equipBestWeapon(bot, { ensureShield: tactic.tactic !== 'heavy_kite' }).catch(() => {});
      this._performMeleeStrike(bot, target, tactic, now);
      if (tactic.tactic === 'creeper_kite' || tactic.tactic === 'heavy_kite' || tactic.tactic === 'wither_kite_milk') {
        this._kiteAway(bot, pos, target.position, 6);
      }
      return true;
    }

    bot.pathfinder?.setGoal?.(new goals.GoalNear(target.position.x, target.position.y, target.position.z, 2.8));
    return true;
  }
}
