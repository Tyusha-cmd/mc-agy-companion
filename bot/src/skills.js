// Vanilla-clean companion skills (v4.0): follow, come, tp, stop, mine, chop, torch, guard, fish,
// chest, give, sleep, craft, recursive_craft, smelt, scan_chests, set_home, go_home, goto_waypoint,
// equip_best, set_mode, farm, tunnel, plan, chat, emote, set_skin.

import pkgPathfinder from 'mineflayer-pathfinder';
import { Vec3 } from 'vec3';
import { isSafeId, isSafeUser, sanitizeChatText, stripNs, VALID_COMPANION_MODES } from './state.js';
import { equipBestArmor, equipBestTool, equipBestWeapon } from './equip.js';
import { recordChestContents, recursiveCraft, scanNearbyChests, smeltItem } from './crafting.js';
import { LumberjackController } from './lumberjack.js';
import { isPosInDeepDark } from './reflex.js';
import { sortChestsSmart } from './storage.js';
import { breedNearbyAnimals } from './farming.js';
import { enchantItemNearby, brewPotionNearby } from './alchemy.js';
import { glideTowardPos } from './elytra.js';

const { goals } = pkgPathfinder;

const BLOCK_ALIASES = {
  coal: ['coal_ore', 'deepslate_coal_ore'],
  '煤': ['coal_ore', 'deepslate_coal_ore'],
  '煤矿': ['coal_ore', 'deepslate_coal_ore'],
  iron: ['iron_ore', 'deepslate_iron_ore'],
  '铁': ['iron_ore', 'deepslate_iron_ore'],
  '铁矿': ['iron_ore', 'deepslate_iron_ore'],
  gold: ['gold_ore', 'deepslate_gold_ore'],
  '金': ['gold_ore', 'deepslate_gold_ore'],
  '金矿': ['gold_ore', 'deepslate_gold_ore'],
  diamond: ['diamond_ore', 'deepslate_diamond_ore'],
  '钻石': ['diamond_ore', 'deepslate_diamond_ore'],
  copper: ['copper_ore', 'deepslate_copper_ore'],
  '铜': ['copper_ore', 'deepslate_copper_ore'],
  stone: ['stone', 'cobblestone', 'deepslate'],
  '石头': ['stone', 'cobblestone', 'deepslate'],
  wood: ['oak_log', 'birch_log', 'spruce_log', 'jungle_log', 'acacia_log', 'dark_oak_log', 'cherry_log', 'pale_oak_log', 'mangrove_log'],
  '木头': ['oak_log', 'birch_log', 'spruce_log', 'jungle_log', 'acacia_log', 'dark_oak_log', 'cherry_log', 'pale_oak_log', 'mangrove_log'],
  '树': ['oak_log', 'birch_log', 'spruce_log', 'jungle_log', 'acacia_log', 'dark_oak_log', 'cherry_log', 'pale_oak_log', 'mangrove_log'],
};

const SAPLING_FOR_LOG = {
  oak_log: 'oak_sapling',
  birch_log: 'birch_sapling',
  spruce_log: 'spruce_sapling',
  jungle_log: 'jungle_sapling',
  acacia_log: 'acacia_sapling',
  dark_oak_log: 'dark_oak_sapling',
  cherry_log: 'cherry_sapling',
  pale_oak_log: 'pale_oak_sapling',
  mangrove_log: 'mangrove_propagule',
};

const CROP_MATURE_AGE = {
  wheat: { age: 7, seed: 'wheat_seeds' },
  carrots: { age: 7, seed: 'carrot' },
  potatoes: { age: 7, seed: 'potato' },
  beetroots: { age: 3, seed: 'beetroot_seeds' },
  nether_wart: { age: 3, seed: 'nether_wart' },
};

const HOSTILE_NAMES = new Set([
  'zombie', 'skeleton', 'creeper', 'spider', 'cave_spider', 'witch',
  'enderman', 'pillager', 'vindicator', 'evoker', 'drowned', 'husk',
  'stray', 'bogged', 'phantom', 'slime', 'magma_cube', 'blaze', 'wither_skeleton',
]);

const KEEP_ITEMS = new Set([
  'torch', 'soul_torch', 'fishing_rod', 'shield', 'water_bucket', 'bucket', 'bow', 'arrow',
  'bread', 'cooked_beef', 'cooked_porkchop', 'cooked_chicken', 'cooked_salmon',
  'cooked_mutton', 'cooked_cod', 'baked_potato', 'golden_carrot', 'apple',
  'crafting_table', 'furnace',
]);

function isProtectedItem(name) {
  const n = stripNs(name);
  if (KEEP_ITEMS.has(n)) return true;
  return (
    n.endsWith('_sword') || n.endsWith('_pickaxe') || n.endsWith('_axe') ||
    n.endsWith('_shovel') || n.endsWith('_hoe') || n.endsWith('_helmet') ||
    n.endsWith('_chestplate') || n.endsWith('_leggings') || n.endsWith('_boots')
  );
}

function safeCount(raw, fallback = 4, min = 1, max = 64) {
  const n = Number(raw);
  if (!Number.isFinite(n)) return fallback;
  return Math.max(min, Math.min(max, Math.floor(n)));
}

const TRADE_ALIASES = {
  '经验修补': 'mending',
  '修补': 'mending',
  '耐久': 'unbreaking',
  '时运': 'fortune',
  '精准采集': 'silk_touch',
  '锋利': 'sharpness',
  '保护': 'protection',
  '效率': 'efficiency',
  '无限': 'infinity',
  '力量': 'power',
  '抢夺': 'looting',
  '摔落保护': 'feather_falling',
  '绿宝石': 'emerald',
  '书架': 'bookshelf',
  '金胡萝卜': 'golden_carrot',
};

function normalizeTradeQuery(raw) {
  const s = String(raw || '').trim().toLowerCase();
  if (!s) return '';
  return TRADE_ALIASES[s] || s;
}

function tradeTextOf(trade, registry = null) {
  const parts = [];
  const out = trade?.outputItem;
  if (out?.name) parts.push(String(out.name).toLowerCase());
  if (out?.displayName) parts.push(String(out.displayName).toLowerCase());
  if (out?.nbt) parts.push(JSON.stringify(out.nbt).toLowerCase());
  if (out?.components) {
    parts.push(JSON.stringify(out.components).toLowerCase());
    // MC 26.1/26.2 stores enchantments as numeric IDs inside stored_enchantments/enchantments components
    const comps = Array.isArray(out.components) ? out.components : Object.values(out.components);
    for (const c of comps) {
      if (!c || typeof c !== 'object') continue;
      const list = c.data?.enchantments || c.enchantments;
      if (Array.isArray(list)) {
        for (const ench of list) {
          const eid = ench?.id;
          const eObj = eid !== undefined ? registry?.enchantments?.[eid] : null;
          if (eObj?.name) parts.push(String(eObj.name).toLowerCase());
          if (eObj?.displayName) parts.push(String(eObj.displayName).toLowerCase());
        }
      }
    }
  }
  return parts.join(' ');
}

export function parseTradeMatches(trades, query = '', registry = null) {
  const q = normalizeTradeQuery(query);
  const results = [];
  (Array.isArray(trades) ? trades : []).forEach((tr, idx) => {
    if (!tr || !tr.outputItem) return;
    const text = tradeTextOf(tr, registry);
    if (q && !text.includes(q)) return;
    const in1 = tr.inputItem1 ? `${tr.inputItem1.name}×${tr.inputItem1.count}` : '';
    const in2 = tr.inputItem2 ? `${tr.inputItem2.name}×${tr.inputItem2.count}` : '';
    const out = `${tr.outputItem.name}×${tr.outputItem.count}`;
    results.push({
      index: idx,
      input: [in1, in2].filter(Boolean).join('+'),
      output: out,
      outputName: stripNs(tr.outputItem.name),
      disabled: Boolean(tr.tradeDisabled),
      nbTradeUses: Number(tr.nbTradeUses || 0),
      maximumNbTradeUses: Number(tr.maximumNbTradeUses || 0),
      rawText: text,
    });
  });
  return results;
}

export function resolveBoatPortalFollow(bot, ownerInfo) {
  if (!bot || !bot.entity) return { action: 'none' };
  const botInBoat = Boolean(String(bot.vehicle?.name || '').toLowerCase().includes('boat'));
  if (!ownerInfo) {
    const portal = bot.findBlock?.({
      point: bot.entity.position,
      matching: (b) => b && stripNs(b.name) === 'nether_portal',
      maxDistance: 14,
    });
    if (portal) return { action: 'enter_portal', pos: portal.position };
    return { action: 'none' };
  }
  const ownerEnt = ownerInfo.entity;
  const ownerInBoat = Boolean(String(ownerEnt?.vehicle?.name || '').toLowerCase().includes('boat'));
  if (ownerInBoat && !botInBoat) {
    let bestBoat = null;
    let bestDist = 4.6;
    for (const ent of Object.values(bot.entities || {})) {
      if (!ent || !ent.position) continue;
      if (!String(ent.name || '').toLowerCase().includes('boat')) continue;
      const d = ent.position.distanceTo(bot.entity.position);
      if (d < bestDist) {
        bestDist = d;
        bestBoat = ent;
      }
    }
    if (bestBoat) return { action: 'mount_boat', boat: bestBoat };
  }
  if (botInBoat && !ownerInBoat && bot.entity.position.distanceTo(ownerEnt.position) > 3.5) {
    return { action: 'dismount_boat' };
  }
  return { action: 'none' };
}

export class CompanionSkills {
  constructor(getBot, store, body, getBuilder = null, getCombat = null) {
    this.getBot = getBot;
    this.store = store;
    this.body = body;
    this.getBuilder = getBuilder;
    this.getCombat = getCombat;
    this.mode = 'idle'; // 'idle' | 'follow' | 'mining' | 'fishing' | 'chopping' | 'farming' | 'tunneling' | 'crafting'
    this.stopToken = 0;
    this._lastAutoTorchAt = 0;
    this._lastAutoSleepAt = 0;
    this._lastBaseTendAt = 0;
    this._lastInvWarnAt = 0;
  }

  _nextToken() {
    this.stopToken += 1;
    return this.stopToken;
  }

  stopAll(silent = false) {
    this._nextToken();
    this.mode = 'idle';
    const bot = this.getBot();
    if (bot) {
      try { bot.pathfinder?.setGoal(null); } catch {}
      try { bot.pvp?.stop(); } catch {}
      try { bot.clearControlStates(); } catch {}
    }
    if (!silent) {
      this.store.finishTask('stopped', '已停止当前动作');
    }
    return { ok: true, message: '已原地停下' };
  }

  stopIfNoisy() {
    if (['mining', 'tunneling', 'chopping', 'follow'].includes(this.mode)) {
      this._nextToken();
      this.mode = 'idle';
      const bot = this.getBot();
      try { bot?.pvp?.stop(); } catch {}
      this.store.finishTask('paused', '检测到深暗之域，已潜行避让');
    }
  }

  async execute(payload = {}) {
    const bot = this.getBot();
    if (!bot || !bot.entity) {
      return { ok: false, error: '实体伙伴尚未连入游戏' };
    }
    const action = String(payload.action || '').trim().toLowerCase();
    const target = String(payload.target || '').trim();
    const count = safeCount(payload.count, 4, 1, 32);

    switch (action) {
      case 'stop':
        return this.stopAll(false);
      case 'follow':
        return this.followOwner();
      case 'come':
        return this.comeToOwner();
      case 'tp':
        return this.teleportToOwner();
      case 'mine':
        return this.mineResource(target || 'iron_ore', count);
      case 'chop':
      case 'lumber':
      case 'forest_chop':
        return this.chopForest(
          safeCount(payload.trees ?? payload.count, 4, 1, 12),
          target,
          payload.seek_forest !== false,
          Boolean(payload.return_to_origin)
        );
      case 'torch':
        return this.placeTorch({ finishTask: false });
      case 'guard':
        return this.toggleGuard(payload.enabled);
      case 'fish':
        return this.goFish(count);
      case 'chest':
        return this.depositChest();
      case 'scan_chests':
        return this.scanChests(safeCount(payload.maxDist, 16, 4, 24));
      case 'sort_chests':
        return sortChestsSmart(bot, this.store, {
          maxDist: safeCount(payload.maxDist, 16, 4, 24),
          isProtectedItem,
        });
      case 'breed_animals':
        return breedNearbyAnimals(bot, this.store, {
          maxDist: safeCount(payload.maxDist, 18, 4, 28),
          maxPairs: safeCount(payload.maxPairs, 6, 1, 8),
        });
      case 'farm_and_breed': {
        const fRes = await this.farmCrops(safeCount(payload.count, 16, 1, 32));
        const bRes = await breedNearbyAnimals(bot, this.store, { maxDist: 18, maxPairs: 6 });
        return {
          ok: Boolean(fRes?.ok || bRes?.ok),
          farm: fRes,
          breed: bRes,
          message: `${fRes?.message || fRes?.error || '农田无成熟作物'}；${bRes?.message || bRes?.error || '暂无可喂动物'}`,
        };
      }
      case 'recover_items':
        return this.recoverDeathItems();
      case 'enchant_item':
        return enchantItemNearby(bot, this.store, {
          target: String(payload.target || ''),
          tier: safeCount(payload.tier, 2, 0, 2),
          maxDist: safeCount(payload.maxDist, 16, 4, 24),
        });
      case 'brew_potion':
        return brewPotionNearby(bot, this.store, {
          potion: String(payload.potion || target || 'fire_resistance'),
          extend: Boolean(payload.extend),
          maxDist: safeCount(payload.maxDist, 16, 4, 24),
        });
      case 'elytra_follow': {
        const ownerInfo = this.store.findOwnerEntity(bot);
        if (!ownerInfo?.entity?.position) {
          return { ok: false, error: '附近没有发现你的位置，无法起飞跟飞' };
        }
        const gRes = await glideTowardPos(bot, this.store, ownerInfo.entity.position, { useFirework: payload.useFirework !== false });
        if (gRes.ok) return gRes;
        const fRes = this.followOwner();
        return { ...fRes, elytraFallback: true, message: `${gRes.error || '无法滑翔'}，已切换为地面跟随` };
      }
      case 'scan_villagers':
        return this.scanVillagers(String(payload.query || target || ''));
      case 'trade_villager':
        return this.tradeVillager(String(payload.query || target || ''), safeCount(payload.count, 1, 1, 16));
      case 'give':
        return this.giveItem(target, count);
      case 'sleep':
        return this.sleepNearbyBed();
      case 'craft':
        return this.craftItem(target || 'torch', count);
      case 'recursive_craft':
        return this.runRecursiveCraft(payload.steps || [], target || 'item');
      case 'smelt':
        return this.runSmelt(target || 'iron_ingot', count);
      case 'equip_best':
        return this.equipBestAll();
      case 'set_home':
        return this.setHome(payload);
      case 'go_home':
        return this.goHome();
      case 'goto_waypoint':
        return this.gotoWaypoint(payload);
      case 'set_mode':
        return this.setCompanionMode(target || payload.mode || 'follow');
      case 'farm':
        return this.farmCrops(count);
      case 'tunnel':
        return this.digTunnel(safeCount(payload.length ?? payload.count, 8, 2, 32));
      case 'plan':
        return this.runPlan(payload.steps || [], payload.name || '多步计划');
      case 'clear_mobs': {
        const combat = this.getCombat ? this.getCombat() : null;
        if (combat) {
          this.store.config.guardEnabled = true;
          const engaged = combat.tick({ forceEngage: true, scanRange: safeCount(payload.range ?? 18, 18, 6, 28) });
          return { ok: true, message: engaged ? '已开启战神清怪模式，正在清理周围怪物！' : '周围挺安全的，暂时没有发现怪物～' };
        }
        return this.toggleGuard(true);
      }
      case 'combat_style': {
        const st = ['auto', 'melee', 'ranged'].includes(target) ? target : 'auto';
        this.store.combatStyle = st;
        const lbl = st === 'ranged' ? '远程弓箭优先' : st === 'melee' ? '纯近战跳劈' : '自动全能战神';
        return { ok: true, combatStyle: st, message: `战斗风格已切换为「${lbl}」` };
      }
      case 'retreat': {
        this.stopAll(true);
        const ownerInfo = this.store.findOwnerEntity(bot);
        const home = this.store.getWaypoint('home');
        if (ownerInfo) {
          bot.pathfinder?.setGoal?.(new goals.GoalNear(ownerInfo.entity.position.x, ownerInfo.entity.position.y, ownerInfo.entity.position.z, 2.5));
          return { ok: true, message: '收到，立刻脱离战斗往你身边撤！' };
        }
        if (home && home.dimension === String(bot.game?.dimension || 'minecraft:overworld')) {
          return this.goHome();
        }
        return { ok: true, message: '已停止进攻并就地戒备撤退！' };
      }
      case 'sync_waypoints':
        if (Array.isArray(payload.waypoints)) {
          for (const wp of payload.waypoints) {
            if (wp && wp.name) this.store.setWaypoint(wp.name, wp);
          }
          return { ok: true, count: this.store.waypoints.size };
        }
        return { ok: false, error: 'waypoints 必须为数组' };
      case 'chat': {
        const cleanMsg = sanitizeChatText(payload.message);
        if (!cleanMsg) {
          return { ok: false, error: '消息为空或禁止发送斜杠命令' };
        }
        await this.store.enqueueCommand(bot, cleanMsg);
        return { ok: true, message: '已发送聊天' };
      }
      case 'emote':
        await this.body.triggerEmote(target || 'happy');
        return { ok: true, message: `已播动作 ${target || 'happy'}` };
      case 'set_skin':
        if (target === 'vanilla_2d' || target === 'reset') {
          if (isSafeUser(bot.username)) {
            await this.store.enqueueCommand(bot, `/cpm setskin -r ${bot.username}`);
          }
          this.store.config.skinVariant = 'vanilla_2d';
          return { ok: true, message: '已重置为原版 2D 皮肤' };
        }
        this.store.config.skinVariant = target || this.store.config.skinVariant;
        return {
          ok: true,
          message: `已切换外观档案为 ${this.store.config.skinVariant}（游戏内可在 CPM 菜单导入对应 .cpmproject 立即生效）`,
        };
      default:
        return { ok: false, error: `未知动作: ${action}` };
    }
  }

  setCompanionMode(modeName) {
    const m = String(modeName || '').trim().toLowerCase();
    if (!VALID_COMPANION_MODES.has(m)) {
      return { ok: false, error: `不支持的伙伴模式: ${m}` };
    }
    this.store.config.companionMode = m;
    if (m === 'follow' || m === 'free') {
      this.followOwner();
    } else if (m === 'guard') {
      this.store.config.guardEnabled = true;
    } else if (m === 'base_keeper') {
      const home = this.store.getWaypoint('home');
      if (home && home.dimension === String(this.getBot()?.game?.dimension || 'minecraft:overworld')) {
        this.gotoWaypoint({ ...home, name: 'home' });
      }
    }
    const labels = {
      follow: '陪玩跟随',
      free: '自由陪伴',
      base_keeper: '基地管家',
      miner: '矿洞搭子',
      builder: '建筑助手',
      guard: '护卫模式',
    };
    return { ok: true, mode: m, message: `已切换至「${labels[m] || m}」模式` };
  }

  setHome(payload = {}) {
    const bot = this.getBot();
    const p = bot.entity.position;
    const x = Number.isFinite(Number(payload.x)) ? Number(payload.x) : Math.round(p.x * 10) / 10;
    const y = Number.isFinite(Number(payload.y)) ? Number(payload.y) : Math.round(p.y * 10) / 10;
    const z = Number.isFinite(Number(payload.z)) ? Number(payload.z) : Math.round(p.z * 10) / 10;
    const dim = String(payload.dimension || bot.game?.dimension || 'minecraft:overworld');
    const name = String(payload.name || 'home').trim() || 'home';
    const wp = { name, x, y, z, dimension: dim, tag: payload.tag || '基地' };
    this.store.setWaypoint(name, wp);
    this.store.emitEvent('waypoint_set', `已记下基地坐标 (${Math.round(x)}, ${Math.round(y)}, ${Math.round(z)})！`, { waypoint: wp });
    return { ok: true, waypoint: wp, message: `已将「${name}」设为 (${Math.round(x)}, ${Math.round(y)}, ${Math.round(z)})` };
  }

  goHome() {
    const home = this.store.getWaypoint('home');
    if (!home) return { ok: false, error: '尚未设置基地坐标，请先点「设家」或说「记住这里」' };
    return this.gotoWaypoint(home);
  }

  gotoWaypoint(payload = {}) {
    const bot = this.getBot();
    const name = String(payload.name || payload.target || '').trim();
    const wp = (Number.isFinite(Number(payload.x)) && Number.isFinite(Number(payload.y)) && Number.isFinite(Number(payload.z)))
      ? {
          name: name || '目标点',
          x: Number(payload.x),
          y: Number(payload.y),
          z: Number(payload.z),
          dimension: String(payload.dimension || bot.game?.dimension || 'minecraft:overworld'),
        }
      : this.store.getWaypoint(name);

    if (!wp) return { ok: false, error: `找不到传送点: ${name || 'home'}` };

    const curDim = String(bot.game?.dimension || 'minecraft:overworld').toLowerCase();
    const wpDim = String(wp.dimension || 'minecraft:overworld').toLowerCase();
    if (curDim !== wpDim) {
      return {
        ok: false,
        crossDimension: true,
        error: `跨维度提示：当前在 ${curDim.replace('minecraft:', '')}，目标「${wp.name}」在 ${wpDim.replace('minecraft:', '')}，请先过传送门！`,
      };
    }

    this._nextToken();
    this.mode = 'idle';
    const dist = Math.round(bot.entity.position.distanceTo(new Vec3(wp.x, wp.y, wp.z)));
    const eta = Math.ceil(dist / 4.3);
    this.store.setTask('waypoint', `前往「${wp.name}」（约 ${dist}m · ETA ${eta}s）`, [
      { text: `寻路至 (${Math.round(wp.x)}, ${Math.round(wp.y)}, ${Math.round(wp.z)})`, status: 'active' },
    ]);
    bot.pathfinder.setGoal(new goals.GoalNear(wp.x, wp.y, wp.z, 2));
    return { ok: true, distance: dist, etaSec: eta, message: `正在前往「${wp.name}」，距离约 ${dist} 格（预计 ${eta} 秒）` };
  }

  async equipBestAll() {
    const bot = this.getBot();
    const armorEquipped = await equipBestArmor(bot);
    const weapon = await equipBestWeapon(bot, { ensureShield: true });
    return {
      ok: true,
      armorEquipped,
      weapon: weapon?.name || '',
      message: `已整理装备：更新 ${armorEquipped} 件护甲${weapon ? `，手持 ${weapon.name}` : ''}`,
    };
  }

  async scanChests(maxDist = 16) {
    const bot = this.getBot();
    const token = this._nextToken();
    this.store.setTask('scan_chests', `扫描附近 ${maxDist}m 箱子`, [{ text: '遍历附近容器建立索引', status: 'active' }]);
    const res = await scanNearbyChests(bot, this.store, maxDist, { isCancelled: () => this.stopToken !== token });
    if (this.stopToken === token) {
      this.store.finishTask(res.ok ? 'done' : 'error', res.message || res.error || '扫描完成');
    }
    return res;
  }

  async runRecursiveCraft(steps, targetName = '') {
    const bot = this.getBot();
    const token = this._nextToken();
    this.mode = 'crafting';
    this.store.setTask('craft', `自动合成 ${targetName}`, [{ text: `执行 ${steps.length} 步合成链`, status: 'active' }]);
    try {
      const res = await recursiveCraft(bot, steps, this.store, { isCancelled: () => this.stopToken !== token });
      if (this.stopToken === token) {
        this.store.finishTask(res.ok ? 'done' : 'error', res.message || res.error || '');
      }
      return res;
    } finally {
      if (this.stopToken === token) this.mode = 'idle';
    }
  }

  async runSmelt(itemName, count = 1) {
    const bot = this.getBot();
    const token = this._nextToken();
    this.mode = 'crafting';
    this.store.setTask('smelt', `烧炼 ${itemName} ×${count}`, [{ text: '寻找熔炉/高炉/烟熏炉并加燃料', status: 'active' }]);
    (async () => {
      try {
        const res = await smeltItem(bot, itemName, count, this.store, { isCancelled: () => this.stopToken !== token });
        if (this.stopToken === token) {
          this.store.finishTask(res.ok ? 'done' : 'error', res.message || res.error || '');
          this.store.emitEvent(res.ok ? 'task_done' : 'build_error', res.message || res.error || '');
        }
      } finally {
        if (this.stopToken === token) this.mode = 'idle';
      }
    })();
    return { ok: true, message: `开始烧炼 ${itemName} ×${count}` };
  }

  async recoverDeathItems() {
    const bot = this.getBot();
    if (!bot || !bot.entity) return { ok: false, error: '实体伙伴尚未连入游戏' };
    const death = this.store.lastDeathPos || this.store.getWaypoint('last_death');
    if (!death) {
      return { ok: false, error: '还没有记录到阵亡坐标哦～' };
    }
    const curDim = String(bot.game?.dimension || 'minecraft:overworld').toLowerCase();
    if (death.dimension && String(death.dimension).toLowerCase() !== curDim) {
      return { ok: false, error: `阵亡点在 ${String(death.dimension).replace(/^minecraft:/, '')}，请先一起过传送门再跑尸` };
    }
    const targetPos = new Vec3(Number(death.x), Number(death.y), Number(death.z));
    if (isPosInDeepDark(bot, targetPos)) {
      return { ok: false, error: '阵亡点在深暗之域附近，为防监守者已取消自动跑尸' };
    }
    this.store.setTask('recover_items', `跑尸捡装备 (${Math.round(targetPos.x)}, ${Math.round(targetPos.y)}, ${Math.round(targetPos.z)})`);
    try {
      if (bot.pathfinder?.goto && bot.entity.position.distanceTo(targetPos) > 2.8) {
        await bot.pathfinder.goto(new goals.GoalNear(targetPos.x, targetPos.y, targetPos.z, 1.8));
      }
      // Wait briefly to magnetize nearby dropped items
      await new Promise((r) => setTimeout(r, 900));
      let collected = 0;
      const nearbyDrops = Object.values(bot.entities || {})
        .filter((e) => e && e.position && (String(e.name || '').toLowerCase() === 'item' || e.type === 'object') && e.position.distanceTo(targetPos) <= 8)
        .slice(0, 8);
      for (const drop of nearbyDrops) {
        try {
          if (bot.pathfinder?.goto) {
            await bot.pathfinder.goto(new goals.GoalNear(drop.position.x, drop.position.y, drop.position.z, 1.0));
          }
          collected += 1;
        } catch {}
      }
      await equipBestArmor(bot).catch(() => {});
      this.store.finishTask('done', `已跑尸抵达阵亡点并回收掉落物（接触 ${collected} 处）`);
      return {
        ok: true,
        collected,
        pos: { x: Math.round(targetPos.x), y: Math.round(targetPos.y), z: Math.round(targetPos.z) },
        message: `跑尸到位啦！已尽力回收掉落物并重新穿戴最优装备～`,
      };
    } catch (e) {
      const msg = String(e?.message || e).slice(0, 100);
      this.store.finishTask('error', `跑尸受阻: ${msg}`);
      return { ok: false, error: `跑尸途中受阻：${msg}` };
    }
  }

  async runPlan(rawSteps, planName = '多步计划') {
    if (!Array.isArray(rawSteps) || !rawSteps.length) {
      return { ok: false, error: '计划步骤为空' };
    }
    const token = this._nextToken();
    this.store.planSteps = rawSteps.map((st, idx) => ({
      id: idx + 1,
      action: String(st.action || '').trim().toLowerCase(),
      args: st.args && typeof st.args === 'object' ? st.args : {},
      title: String(st.title || st.action || `步骤 ${idx + 1}`).slice(0, 48),
      status: 'pending',
      retries: 0,
      max_retries: Math.max(0, Math.min(3, Number(st.max_retries ?? 2))),
      error: '',
    }));
    this.store.setTask('plan', `多步计划：${planName}`, this.store.planSteps.map((s) => ({ text: s.title, status: s.status })));

    (async () => {
      try {
        for (const step of this.store.planSteps) {
          if (this.stopToken !== token) return;
          step.status = 'active';
          let ok = false;
          while (step.retries <= step.max_retries && this.stopToken === token) {
            const out = await this.execute({ action: step.action, ...(step.args || {}) });
            if (out?.ok) {
              step.status = 'done';
              step.error = '';
              ok = true;
              break;
            }
            step.retries += 1;
            step.error = String(out?.error || '执行失败').slice(0, 120);
            if (step.retries <= step.max_retries) {
              await new Promise((r) => setTimeout(r, 800));
            }
          }
          if (!ok) {
            step.status = 'failed';
            this.store.finishTask('error', `计划中断于「${step.title}」: ${step.error}`);
            this.store.emitEvent('plan_failed', `计划「${planName}」卡在「${step.title}」啦：${step.error}`);
            return;
          }
        }
        if (this.stopToken === token) {
          this.store.finishTask('done', `计划「${planName}」全部完成！`);
          this.store.emitEvent('task_done', `计划「${planName}」全部搞定啦！`);
        }
      } catch (err) {
        if (this.stopToken === token) {
          this.store.finishTask('error', `计划异常: ${err.message}`);
        }
      }
    })();

    return { ok: true, message: `已启动多步计划「${planName}」（${rawSteps.length} 步）`, plan_steps: this.store.planSteps };
  }

  followOwner() {
    const bot = this.getBot();
    const ownerInfo = this.store.findOwnerEntity(bot);
    if (!ownerInfo) return { ok: false, error: '附近找不到你，请先靠近或点「传到身边」' };
    this._nextToken();
    this.mode = 'follow';
    this.store.setTask('follow', `跟随 ${ownerInfo.username}`, [
      { text: `锁定目标 ${ownerInfo.username}`, status: 'done' },
      { text: '保持 2.5 格伴随距离', status: 'active' },
    ]);
    bot.pathfinder.setGoal(new goals.GoalFollow(ownerInfo.entity, 2.5), true);
    return { ok: true, message: `开始跟着 ${ownerInfo.username}` };
  }

  comeToOwner() {
    const bot = this.getBot();
    const ownerInfo = this.store.findOwnerEntity(bot);
    if (!ownerInfo) return { ok: false, error: '附近找不到你' };
    this._nextToken();
    this.mode = 'idle';
    const op = ownerInfo.entity.position;
    this.store.setTask('come', `跑向 ${ownerInfo.username}`, [{ text: '寻路靠近玩家', status: 'active' }]);
    bot.pathfinder.setGoal(new goals.GoalNear(op.x, op.y, op.z, 2));
    return { ok: true, message: '正在跑向你' };
  }

  teleportToOwner() {
    const bot = this.getBot();
    const owner = this.store.findOwnerEntity(bot)?.username || this.store.config.owner;
    if (!owner || !isSafeUser(owner) || !isSafeUser(bot.username)) {
      return { ok: false, error: '主人或伙伴玩家名不合法，无法传送' };
    }
    this.store.enqueueCommand(bot, `/tp ${bot.username} ${owner}`).catch(() => {});
    this.body.triggerEmote('wave').catch(() => {});
    this.store.finishTask('done', `已传送到 ${owner} 身边`);
    return { ok: true, message: `已请求传送到 ${owner} 身边` };
  }

  toggleGuard(explicit) {
    const next = typeof explicit === 'boolean' ? explicit : !this.store.config.guardEnabled;
    this.store.config.guardEnabled = next;
    if (!next) {
      try { this.getBot()?.pvp?.stop(); } catch {}
    }
    return { ok: true, guardEnabled: next, message: next ? '护卫模式已开启' : '护卫模式已关闭' };
  }

  async mineResource(target, count = 4) {
    const bot = this.getBot();
    const token = this._nextToken();
    this.mode = 'mining';
    const cleanTarget = stripNs(target);
    const names = BLOCK_ALIASES[target.toLowerCase()] || BLOCK_ALIASES[cleanTarget] || [cleanTarget];
    const ids = names
      .filter((n) => isSafeId(n))
      .map((n) => bot.registry.blocksByName[n]?.id)
      .filter((id) => typeof id === 'number');
    if (!ids.length) {
      this.mode = 'idle';
      this.store.finishTask('error', `未识别方块 ${target}`);
      return { ok: false, error: `未识别方块: ${target}` };
    }

    const steps = [];
    for (let i = 0; i < count; i++) {
      steps.push({ text: `采集 ${target} (${i + 1}/${count})`, status: i === 0 ? 'active' : 'pending' });
    }
    this.store.setTask('mine', `采集 ${target} ×${count}`, steps);

    (async () => {
      let mined = 0;
      try {
        for (let i = 0; i < count; i++) {
          if (this.stopToken !== token) return;
          const rawBlocks = bot.findBlocks({ matching: ids, maxDistance: 36, count: 24 }) || [];
          const safePositions = rawBlocks.filter((pos) => !isPosInDeepDark(bot, pos));
          if (!safePositions.length) {
            if (rawBlocks.length > 0) {
              this.store.emitEvent('deep_dark_avoid', `附近的 ${target} 都在深暗之域里，太危险啦我先绕开！`);
            } else {
              this.store.emitEvent('task_done', `附近 36 格找不到更多 ${target}（已挖 ${mined} 个）`);
            }
            break;
          }
          safePositions.sort((a, b) => bot.entity.position.distanceTo(a) - bot.entity.position.distanceTo(b));
          const block = bot.blockAt(safePositions[0]);
          if (!block) break;
          if (this.store.taskSteps[i]) this.store.taskSteps[i].status = 'active';
          await equipBestTool(bot, block);
          await bot.collectBlock.collect(block);
          mined += 1;
          if (this.store.taskSteps[i]) this.store.taskSteps[i].status = 'done';
        }
        if (this.stopToken === token) {
          this.store.finishTask('done', `已采集 ${target} ×${mined}`);
          this.mode = 'idle';
        }
      } catch (err) {
        if (this.stopToken === token) {
          this.store.finishTask('error', `挖矿中断: ${err.message}`);
          this.mode = 'idle';
        }
      }
    })();

    return { ok: true, message: `开始采集 ${target} ×${count}` };
  }

  async chopTree(count = 4) {
    return this.chopForest(count, '', true, false);
  }

  async chopForest(trees = 4, target = '', seekForest = true, returnToOrigin = false) {
    const token = this._nextToken();
    this.mode = 'chopping';
    const count = safeCount(trees, 4, 1, 12);
    const controller = new LumberjackController(
      this.getBot,
      this.store,
      () => this.stopToken !== token
    );

    (async () => {
      try {
        const res = await controller.runForestHarvest({
          trees: count,
          target,
          seekForest,
          returnToOrigin,
        });
        if (this.stopToken === token) {
          this.store.finishTask(res.ok ? 'done' : 'warning', res.message || '砍树任务结束');
          this.store.emitEvent('lumber_done', res.message || '砍树补苗完成');
          this.mode = 'idle';
        }
      } catch (err) {
        if (this.stopToken === token) {
          this.store.finishTask('error', `森林砍树中断: ${err.message}`);
          this.mode = 'idle';
        }
      }
    })();

    const label = target ? `${target} ` : '';
    return {
      ok: true,
      message: `出发去森林砍 ${count} 棵${label}树啦（高树自动搭柱/2×2螺旋），砍完回访树桩捡树苗补种！`,
    };
  }

  async farmCrops(maxCrops = 16) {
    const bot = this.getBot();
    const token = this._nextToken();
    this.mode = 'farming';
    this.store.setTask('farm', `收菜补种 ×${maxCrops}`, [{ text: '寻找成熟农作物', status: 'active' }]);

    (async () => {
      let harvested = 0;
      try {
        for (let i = 0; i < maxCrops; i++) {
          if (this.stopToken !== token) return;
          const crop = bot.findBlock({
            matching: (b) => {
              if (!b || !(b.name in CROP_MATURE_AGE)) return false;
              const props = b.getProperties?.() || {};
              const age = Number(props.age ?? -1);
              return age >= CROP_MATURE_AGE[b.name].age;
            },
            maxDistance: 18,
          });
          if (!crop) break;
          const cropInfo = CROP_MATURE_AGE[crop.name];
          const spot = crop.position.clone();
          if (bot.entity.position.distanceTo(spot) > 3.8) {
            await bot.pathfinder.goto(new goals.GoalNear(spot.x, spot.y, spot.z, 2.0));
          }
          if (this.stopToken !== token) return;
          await bot.dig(crop);
          harvested += 1;
          // Replant same seed if available
          const seedItem = bot.inventory.items().find((it) => it.name === cropInfo.seed);
          if (seedItem) {
            try {
              const soil = bot.blockAt(spot.offset(0, -1, 0));
              if (soil && (soil.name === 'farmland' || soil.name === 'soul_sand')) {
                await bot.equip(seedItem, 'hand');
                await bot.placeBlock(soil, new Vec3(0, 1, 0));
              }
            } catch {}
          }
        }
        if (this.stopToken === token) {
          this.store.finishTask('done', `收菜补种完成，共收获 ${harvested} 株`);
          this.mode = 'idle';
        }
      } catch (err) {
        if (this.stopToken === token) {
          this.store.finishTask('error', `收菜中断: ${err.message}`);
          this.mode = 'idle';
        }
      }
    })();

    return { ok: true, message: `开始收菜补种（最多 ${maxCrops} 株）` };
  }

  async digTunnel(length = 8) {
    const bot = this.getBot();
    const token = this._nextToken();
    this.mode = 'tunneling';
    const yaw = bot.entity.yaw;
    // Snap direction to nearest cardinal XZ
    const dx = Math.abs(Math.sin(yaw)) >= Math.abs(Math.cos(yaw)) ? -Math.sign(Math.sin(yaw)) : 0;
    const dz = dx === 0 ? -Math.sign(Math.cos(yaw)) : 0;
    const start = bot.entity.position.floored();
    this.store.setTask('tunnel', `挖掘 1×2 隧道 ${length} 格`, [{ text: '自动插火把 · 遇岩浆中止', status: 'active' }]);

    (async () => {
      let dug = 0;
      try {
        for (let step = 1; step <= length; step++) {
          if (this.stopToken !== token) return;
          const feetPos = start.offset(dx * step, 0, dz * step);
          const headPos = feetPos.offset(0, 1, 0);
          const aheadPos = feetPos.offset(dx, 0, dz);
          const checkPositions = [feetPos, headPos, aheadPos, aheadPos.offset(0, 1, 0)];
          const hitLava = checkPositions.some((p) => {
            const b = bot.blockAt(p);
            return b && b.name.includes('lava');
          });
          if (hitLava) {
            this.store.emitEvent('lava_escape', `前方发现岩浆！已安全停止挖掘（推进 ${dug} 格）`);
            this.store.finishTask('paused', `遇岩浆中止隧道（推进 ${dug} 格）`);
            this.mode = 'idle';
            return;
          }
          if (isPosInDeepDark(bot, aheadPos) || isPosInDeepDark(bot, feetPos)) {
            try { bot.setControlState('sprint', false); } catch {}
            try { bot.setControlState('sneak', true); } catch {}
            this.store.inDeepDark = true;
            this.store.emitEvent('deep_dark_avoid', `前方检测到深暗之域/幽匿方块！已安全中止隧道挖掘，避免惊动监守者（推进 ${dug} 格）`);
            this.store.finishTask('paused', `遇深暗之域中止隧道（推进 ${dug} 格）`);
            this.mode = 'idle';
            return;
          }
          for (const targetPos of [headPos, feetPos]) {
            const blk = bot.blockAt(targetPos);
            if (blk && blk.boundingBox === 'block' && blk.diggable) {
              await equipBestTool(bot, blk);
              await bot.dig(blk);
            }
          }
          await bot.pathfinder.goto(new goals.GoalBlock(feetPos.x, feetPos.y, feetPos.z));
          dug += 1;
          if (step % 8 === 0) {
            await this.placeTorch({ finishTask: false });
          }
        }
        if (this.stopToken === token) {
          this.store.finishTask('done', `隧道完成，推进 ${dug} 格`);
          this.mode = 'idle';
        }
      } catch (err) {
        if (this.stopToken === token) {
          this.store.finishTask('error', `隧道挖掘中断: ${err.message}`);
          this.mode = 'idle';
        }
      }
    })();

    return { ok: true, message: `开始向前挖掘 1×2 安全隧道 ${length} 格` };
  }

  async placeTorch({ finishTask = false } = {}) {
    const bot = this.getBot();
    const torch = bot.inventory.items().find((it) => it.name === 'torch');
    if (!torch) return { ok: false, error: '背包里没有火把' };
    try {
      await bot.equip(torch, 'hand');
      const ground = bot.blockAt(bot.entity.position.offset(0, -1, 0));
      if (!ground || ground.name === 'air' || ground.boundingBox !== 'block') {
        return { ok: false, error: '脚下不是实体方块' };
      }
      await bot.placeBlock(ground, new Vec3(0, 1, 0));
      if (finishTask) {
        this.store.finishTask('done', '已插下一支火把');
      }
      return { ok: true, message: '已插好火把' };
    } catch (err) {
      return { ok: false, error: `插火把失败: ${err.message}` };
    }
  }

  async goFish(casts = 2) {
    const bot = this.getBot();
    const rod = bot.inventory.items().find((it) => it.name === 'fishing_rod');
    if (!rod) return { ok: false, error: '背包里没有钓竿' };
    const water = bot.findBlock({
      matching: (b) => b && b.name === 'water',
      maxDistance: 24,
    });
    if (!water) return { ok: false, error: '附近找不到水域' };
    const token = this._nextToken();
    this.mode = 'fishing';
    this.store.setTask('fish', `钓鱼 ×${casts}`, [
      { text: '靠近水边', status: 'active' },
      { text: '甩竿等待上钩', status: 'pending' },
    ]);

    (async () => {
      try {
        await bot.pathfinder.goto(new goals.GoalNear(water.position.x, water.position.y, water.position.z, 2));
        if (this.stopToken !== token) return;
        await bot.equip(rod, 'hand');
        await bot.lookAt(water.position.offset(0.5, 0.2, 0.5));
        for (let i = 0; i < casts; i++) {
          if (this.stopToken !== token) return;
          if (this.store.taskSteps[1]) this.store.taskSteps[1].status = 'active';
          await bot.fish();
        }
        if (this.stopToken === token) {
          this.store.finishTask('done', `钓鱼完成 ×${casts}`);
          this.mode = 'idle';
        }
      } catch (err) {
        if (this.stopToken === token) {
          this.store.finishTask('error', `钓鱼中断: ${err.message}`);
          this.mode = 'idle';
        }
      }
    })();

    return { ok: true, message: '去水边钓鱼啦' };
  }

  async depositChest() {
    const bot = this.getBot();
    const containerNames = new Set(['chest', 'trapped_chest', 'barrel']);
    const ids = Array.from(containerNames)
      .map((n) => bot.registry.blocksByName[n]?.id)
      .filter((id) => typeof id === 'number');
    const positions = bot.findBlocks({ matching: ids, maxDistance: 16, count: 12 }) || [];
    if (!positions.length) return { ok: false, error: '附近 16 格找不到箱子或木桶' };

    const itemsToStore = bot.inventory.items().filter((it) => !isProtectedItem(it.name));
    if (!itemsToStore.length) return { ok: true, message: '背包里没有需要存放的多余物品' };

    let movedTotal = 0;
    for (const p of positions) {
      if (!itemsToStore.some((it) => it.count > 0)) break;
      const chestBlock = bot.blockAt(p);
      if (!chestBlock) continue;
      let chest = null;
      try {
        if (bot.entity.position.distanceTo(p) > 3.8) {
          await bot.pathfinder.goto(new goals.GoalNear(p.x, p.y, p.z, 2.2));
        }
        chest = await bot.openContainer(chestBlock);
        const existingNames = new Set(chest.containerItems().map((ci) => stripNs(ci.name)));
        // Smart sort: deposit items matching existing container contents first, then remaining
        const ordered = [...itemsToStore].sort((a, b) => {
          const ah = existingNames.has(stripNs(a.name)) ? 0 : 1;
          const bh = existingNames.has(stripNs(b.name)) ? 0 : 1;
          return ah - bh;
        });
        for (const it of ordered) {
          const cur = bot.inventory.items().find((x) => x.slot === it.slot && x.type === it.type);
          if (!cur || cur.count <= 0) continue;
          try {
            await chest.deposit(cur.type, null, cur.count);
            movedTotal += cur.count;
            it.count = 0;
          } catch {}
        }
        await recordChestContents(bot, this.store, chestBlock, chest);
      } catch {
        // try next chest
      } finally {
        if (chest) {
          try { chest.close(); } catch {}
        }
      }
    }

    this.store.finishTask('done', `已向箱子存入 ${movedTotal} 件物品`);
    return { ok: true, moved: movedTotal, message: `已智能存入 ${movedTotal} 件物品并更新箱子索引` };
  }

  async giveItem(targetName, count = 1) {
    const bot = this.getBot();
    const ownerInfo = this.store.findOwnerEntity(bot);
    if (!ownerInfo) return { ok: false, error: '附近找不到你' };
    const low = (targetName || '').toLowerCase();
    const item = low
      ? bot.inventory.items().find((it) => it.name.includes(low) || (it.displayName || '').toLowerCase().includes(low))
      : bot.inventory.items()[0];
    if (!item) return { ok: false, error: `背包里没有 ${targetName || '物品'}` };
    try {
      if (bot.entity.position.distanceTo(ownerInfo.entity.position) > 3.5) {
        await bot.pathfinder.goto(new goals.GoalNear(ownerInfo.entity.position.x, ownerInfo.entity.position.y, ownerInfo.entity.position.z, 2.0));
      }
      await bot.lookAt(ownerInfo.entity.position.offset(0, 1.5, 0), true);
      await bot.toss(item.type, null, Math.min(count, item.count));
      this.store.finishTask('done', `已递给你 ${item.name}`);
      return { ok: true, message: `丢给你啦：${item.displayName || item.name}` };
    } catch (err) {
      return { ok: false, error: `递东西失败: ${err.message}` };
    }
  }

  async sleepNearbyBed() {
    const bot = this.getBot();
    if (bot.isSleeping) return { ok: true, message: '我已经睡着啦' };
    const bed = bot.findBlock({
      matching: (b) => b && bot.isABed(b),
      maxDistance: 20,
    });
    if (!bed) return { ok: false, error: '附近 20 格找不到床' };
    try {
      await bot.pathfinder.goto(new goals.GoalNear(bed.position.x, bed.position.y, bed.position.z, 2));
      await bot.sleep(bed);
      this.store.setMood('sleepy', 95);
      this.store.finishTask('done', '乖乖上床睡觉啦');
      return { ok: true, message: '晚安，我去睡觉啦' };
    } catch (err) {
      return { ok: false, error: `睡觉失败: ${err.message}` };
    }
  }

  async craftItem(itemName, count = 1) {
    const bot = this.getBot();
    const clean = stripNs(itemName);
    const itemDef = bot.registry.itemsByName[clean];
    if (!itemDef) return { ok: false, error: `未识别物品: ${itemName}` };
    const table = bot.findBlock({
      matching: (b) => b && b.name === 'crafting_table',
      maxDistance: 12,
    });
    try {
      if (table && bot.entity.position.distanceTo(table.position) > 3.8) {
        await bot.pathfinder.goto(new goals.GoalNear(table.position.x, table.position.y, table.position.z, 2.2));
      }
      const recipes = bot.recipesFor(itemDef.id, null, 1, table || null);
      if (!recipes.length) return { ok: false, error: `材料不足或缺少工作台，暂时无法合成 ${clean}` };
      const craftedTimes = Math.min(count, 8);
      await bot.craft(recipes[0], craftedTimes, table || null);
      this.store.finishTask('done', `已合成 ${clean} ×${craftedTimes}`);
      return { ok: true, crafted: craftedTimes, message: `已合成 ${clean} ×${craftedTimes} 次` };
    } catch (err) {
      return { ok: false, error: `合成失败: ${err.message}` };
    }
  }

  async scanVillagers(query = '') {
    const bot = this.getBot();
    if (!bot || !bot.entity) return { ok: false, error: '实体伙伴尚未连入游戏' };
    const villagers = Object.values(bot.entities || {})
      .filter((e) => e && e.position && stripNs(e.name) === 'villager' && e.position.distanceTo(bot.entity.position) <= 14)
      .sort((a, b) => a.position.distanceTo(bot.entity.position) - b.position.distanceTo(bot.entity.position))
      .slice(0, 6);
    if (!villagers.length) {
      return { ok: false, error: '附近 14 格内没有发现村民' };
    }
    const found = [];
    const qLabel = String(query || '').trim();
    for (const v of villagers) {
      let win = null;
      try {
        if (bot.entity.position.distanceTo(v.position) > 3.2 && bot.pathfinder?.goto) {
          await bot.pathfinder.goto(new goals.GoalNear(v.position.x, v.position.y, v.position.z, 2.2));
        }
        win = await bot.openVillager?.(v);
        if (!win) continue;
        const matches = parseTradeMatches(win.trades || [], qLabel, bot.registry);
        if (matches.length) {
          found.push({
            id: v.id,
            pos: { x: Math.round(v.position.x), y: Math.round(v.position.y), z: Math.round(v.position.z) },
            trades: matches.slice(0, 5),
          });
        }
      } catch {
        // Skip unreachable or busy villager
      } finally {
        try { win?.close?.(); } catch {}
      }
    }
    if (!found.length) {
      const msg = qLabel ? `扫了 ${villagers.length} 位村民，暂未找到「${qLabel}」相关交易` : `扫了 ${villagers.length} 位村民，但暂时没读到可用交易单`;
      return { ok: true, villagers: [], message: msg };
    }
    const first = found[0].trades[0];
    const summary = qLabel
      ? `找到 ${found.length} 位卖「${qLabel}」的村民！最近：${first.input} → ${first.output}`
      : `扫到 ${found.length} 位可交易村民，例如：${first.input} → ${first.output}`;
    this.store.emitEvent('villager_found', summary);
    return { ok: true, villagers: found, message: summary };
  }

  async tradeVillager(query = '', maxTrades = 1) {
    const bot = this.getBot();
    if (!bot || !bot.entity) return { ok: false, error: '实体伙伴尚未连入游戏' };
    const villagers = Object.values(bot.entities || {})
      .filter((e) => e && e.position && stripNs(e.name) === 'villager' && e.position.distanceTo(bot.entity.position) <= 14)
      .sort((a, b) => a.position.distanceTo(bot.entity.position) - b.position.distanceTo(bot.entity.position))
      .slice(0, 6);
    if (!villagers.length) return { ok: false, error: '附近 14 格内没有发现村民' };
    for (const v of villagers) {
      let win = null;
      try {
        if (bot.entity.position.distanceTo(v.position) > 3.2 && bot.pathfinder?.goto) {
          await bot.pathfinder.goto(new goals.GoalNear(v.position.x, v.position.y, v.position.z, 2.2));
        }
        win = await bot.openVillager?.(v);
        if (!win) continue;
        const matches = parseTradeMatches(win.trades || [], query, bot.registry).filter((t) => !t.disabled);
        if (!matches.length) continue;
        const chosen = matches[0];
        await bot.trade?.(win, chosen.index, Math.max(1, Math.min(16, maxTrades)));
        const msg = `已完成交易：${chosen.input} → ${chosen.output}（×${maxTrades}）`;
        this.store.emitEvent('villager_found', msg);
        return { ok: true, trade: chosen, message: msg };
      } catch (err) {
        return { ok: false, error: `交易失败: ${err?.message || err}` };
      } finally {
        try { win?.close?.(); } catch {}
      }
    }
    return { ok: false, error: `未找到可交易的「${query || '任意物品'}」村民` };
  }

  tickGuardAndAmbient() {
    const bot = this.getBot();
    if (!bot || !bot.entity) return;
    const now = Date.now();
    const builderStatus = this.getBuilder ? this.getBuilder()?.getStatus?.() : null;
    const isBuilding = Boolean(builderStatus && builderStatus.status === 'building');
    const cMode = this.store.config.companionMode || 'follow';

    const tod = Number(bot.time?.timeOfDay ?? 0);
    const isNight = tod >= 12541 && tod <= 23458;

    // 1. Auto-sleep when night & idle (or base_keeper)
    if (this.store.config.autoSleep && isNight && !bot.isSleeping && !isBuilding && !this.store.activeTask && now - this._lastAutoSleepAt > 30000) {
      this._lastAutoSleepAt = now;
      this.sleepNearbyBed().catch(() => {});
    }

    // 2. Guard nearby hostile mobs (delegated to 20 TPS CombatEngine; fallback keeps basic guard safe)
    const busyMode = isBuilding || this.store.inDeepDark || cMode === 'builder' || ['mining', 'chopping', 'fishing', 'farming', 'tunneling', 'crafting'].includes(this.mode);
    if (this.store.config.guardEnabled && !bot.isSleeping && !busyMode) {
      const combat = this.getCombat ? this.getCombat() : null;
      const ownerInfo = this.store.findOwnerEntity(bot);
      const anchor = ownerInfo ? ownerInfo.entity.position : bot.entity.position;
      const leash = cMode === 'guard' ? 18 : 14;
      const scanRange = cMode === 'guard' ? 16 : 11;
      if (bot.pvp?.target && ownerInfo && bot.entity.position.distanceTo(ownerInfo.entity.position) > leash) {
        bot.pvp.stop();
        bot.pathfinder.setGoal(new goals.GoalNear(anchor.x, anchor.y, anchor.z, 3));
        return;
      }
      if (combat && (bot.health ?? 20) > 8) {
        combat.tick({ scanRange, anchorPos: anchor });
      }
    }

    // 3. Companion mode ambient behavior: miner trailing + auto-torch + inv full warning
    if (cMode === 'miner' && !isBuilding && this.mode !== 'mining') {
      const ownerInfo = this.store.findOwnerEntity(bot);
      if (ownerInfo) {
        const d = bot.entity.position.distanceTo(ownerInfo.entity.position);
        if (d > 4.2 && !bot.pathfinder?.isMoving?.()) {
          bot.pathfinder.setGoal(new goals.GoalFollow(ownerInfo.entity, 3), true);
        }
      }
      const usedSlots = 36 - (bot.inventory?.emptySlotCount?.() ?? 36);
      if (usedSlots >= 30 && now - this._lastInvWarnAt > 45000) {
        this._lastInvWarnAt = now;
        this.store.emitEvent('inv_full', `矿洞搭子提醒：我背包快满啦（${usedSlots}/36），需要我存箱子吗？`);
      }
    }

    // 3.5 Boat mount/dismount & Nether portal follow when in follow mode
    if (this.mode === 'follow' && !isBuilding && !this.store.inDeepDark) {
      const ownerInfo = this.store.findOwnerEntity(bot);
      const bpFollow = resolveBoatPortalFollow(bot, ownerInfo);
      if (bpFollow.action === 'enter_portal' && bpFollow.pos) {
        bot.pathfinder?.setGoal?.(new goals.GoalNear(bpFollow.pos.x, bpFollow.pos.y, bpFollow.pos.z, 0));
      } else if (bpFollow.action === 'mount_boat' && bpFollow.boat) {
        try { bot.mount?.(bpFollow.boat); } catch {}
      } else if (bpFollow.action === 'dismount_boat') {
        try { bot.dismount?.(); } catch {}
        if (ownerInfo) {
          bot.pathfinder?.setGoal?.(new goals.GoalFollow(ownerInfo.entity, 2.5), true);
        }
      }
    }

    // 4. base_keeper idle tending
    if (cMode === 'base_keeper' && !isBuilding && !this.store.activeTask && !isNight && now - this._lastBaseTendAt > 45000) {
      this._lastBaseTendAt = now;
      const home = this.store.getWaypoint('home');
      if (home && home.dimension === String(bot.game?.dimension || 'minecraft:overworld')) {
        if (bot.entity.position.distanceTo(new Vec3(home.x, home.y, home.z)) > 14) {
          this.gotoWaypoint(home);
        }
      }
    }

    // 4.5 v7.0 Autonomous Life micro-behaviors (low-HP rescue + idle pickup/mature crop tending)
    if (
      this.store.config.autonomousLife !== false &&
      !isBuilding &&
      !this.store.inDeepDark &&
      !this.store.activeTask &&
      !isNight
    ) {
      const ownerInfo = this.store.findOwnerEntity(bot);
      // Instant protective rush when owner drops low HP
      if (ownerInfo && Number(ownerInfo.entity.health ?? 20) <= 10 && now - (this._lastRescueAt || 0) > 15000) {
        const dOwner = bot.entity.position.distanceTo(ownerInfo.entity.position);
        if (dOwner <= 24) {
          this._lastRescueAt = now;
          this.store.config.guardEnabled = true;
          bot.pathfinder?.setGoal?.(new goals.GoalFollow(ownerInfo.entity, 2), true);
          this.store.emitEvent('owner_low_hp', `主人血量偏低（${Math.round(ownerInfo.entity.health ?? 10)} HP），我立刻贴身护卫啦！`);
        }
      } else if ((cMode === 'free' || cMode === 'base_keeper') && now - (this._lastLifeAt || 0) > 18000) {
        this._lastLifeAt = now;
        const pos = bot.entity.position;
        const nearDrop = Object.values(bot.entities || {}).find((e) => {
          if (!e || !e.position) return false;
          const n = stripNs(e.name || e.type || '');
          return n === 'item' && pos.distanceTo(e.position) <= 5.5;
        });
        if (nearDrop) {
          bot.pathfinder?.setGoal?.(new goals.GoalNear(nearDrop.position.x, nearDrop.position.y, nearDrop.position.z, 1), true);
        } else {
          const matureCrop = bot.findBlock?.({
            matching: (blk) => {
              if (!blk) return false;
              const n = stripNs(blk.name);
              if (!['wheat', 'carrots', 'potatoes'].includes(n)) return false;
              const props = blk.getProperties?.() || {};
              return Number(props.age ?? blk.metadata ?? 0) >= 7;
            },
            maxDistance: 8,
          });
          if (matureCrop) {
            this.farmCrops(4).catch(() => {});
          }
        }
      }
    }

    // 5. Auto-torch with 8s cooldown (skip in Deep Dark to avoid sculk vibration!)
    if (this.store.config.autoTorch && !this.store.inDeepDark && !this.store.activeTask && !isBuilding && now - this._lastAutoTorchAt > 8000) {
      const here = bot.blockAt(bot.entity.position);
      const below = bot.blockAt(bot.entity.position.offset(0, -1, 0));
      if (here && below && here.light !== undefined && here.light <= 6 && here.name === 'air' && below.boundingBox === 'block') {
        const torch = bot.inventory.items().find((it) => it.name === 'torch');
        if (torch) {
          this._lastAutoTorchAt = now;
          this.placeTorch({ finishTask: false }).catch(() => {});
        }
      }
    }

    // 6. Ambient mood & state change events
    const raining = Boolean(bot.isRaining);
    if (this.store.lastRainState === false && raining) {
      this.store.emitEvent('rain_start', '天开始下雨啦');
    }
    this.store.lastRainState = raining;

    if (this.store.lastNightState === false && isNight) {
      this.store.emitEvent('night_fall', '天黑啦，注意刷怪');
      this.store.setMood('sleepy', Math.max(40, this.store.mood.energy - 10));
    } else if (this.store.lastNightState === true && !isNight) {
      this.store.setMood('cheerful', Math.min(100, this.store.mood.energy + 20));
    }
    this.store.lastNightState = isNight;
  }
}
