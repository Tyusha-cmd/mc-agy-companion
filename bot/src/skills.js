// Vanilla-clean companion skills: follow, come, tp, stop, mine, chop, torch, guard, fish, chest, give, sleep, craft.

import pkgPathfinder from 'mineflayer-pathfinder';
import { Vec3 } from 'vec3';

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
  wood: ['oak_log', 'birch_log', 'spruce_log', 'jungle_log', 'acacia_log', 'dark_oak_log', 'cherry_log', 'pale_oak_log'],
  '木头': ['oak_log', 'birch_log', 'spruce_log', 'jungle_log', 'acacia_log', 'dark_oak_log', 'cherry_log', 'pale_oak_log'],
  '树': ['oak_log', 'birch_log', 'spruce_log', 'jungle_log', 'acacia_log', 'dark_oak_log', 'cherry_log', 'pale_oak_log'],
};

const SAPLING_FOR_LOG = {
  oak_log: 'oak_sapling',
  birch_log: 'birch_sapling',
  spruce_log: 'spruce_sapling',
  jungle_log: 'jungle_sapling',
  acacia_log: 'acacia_sapling',
  dark_oak_log: 'dark_oak_sapling',
  cherry_log: 'cherry_sapling',
};

const HOSTILE_NAMES = new Set([
  'zombie', 'skeleton', 'creeper', 'spider', 'cave_spider', 'witch',
  'enderman', 'pillager', 'vindicator', 'evoker', 'drowned', 'husk',
  'stray', 'bogged', 'phantom', 'slime', 'magma_cube', 'blaze', 'wither_skeleton',
]);

export class CompanionSkills {
  constructor(getBot, store, body) {
    this.getBot = getBot;
    this.store = store;
    this.body = body;
    this.mode = 'idle'; // 'idle' | 'follow' | 'mining' | 'fishing'
    this.stopToken = 0;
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

  async execute(payload = {}) {
    const bot = this.getBot();
    if (!bot || !bot.entity) {
      return { ok: false, error: '实体伙伴尚未连入游戏' };
    }
    const action = String(payload.action || '').trim().toLowerCase();
    const target = String(payload.target || '').trim();
    const count = Math.max(1, Math.min(32, Number(payload.count || 4)));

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
        return this.chopTree(count);
      case 'torch':
        return this.placeTorch();
      case 'guard':
        return this.toggleGuard(payload.enabled);
      case 'fish':
        return this.goFish(count);
      case 'chest':
        return this.depositChest();
      case 'give':
        return this.giveItem(target, count);
      case 'sleep':
        return this.sleepNearbyBed();
      case 'craft':
        return this.craftItem(target || 'torch', count);
      case 'chat':
        if (payload.message) {
          bot.chat(String(payload.message).slice(0, 220));
          return { ok: true, message: '已发送聊天' };
        }
        return { ok: false, error: '消息为空' };
      case 'emote':
        await this.body.triggerEmote(target || 'happy');
        return { ok: true, message: `已播动作 ${target || 'happy'}` };
      case 'set_skin':
        if (target === 'vanilla_2d' || target === 'reset') {
          bot.chat(`/cpm setskin -r ${bot.username}`);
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
    if (!owner) return { ok: false, error: '未设置主人玩家名' };
    bot.chat(`/tp ${bot.username} ${owner}`);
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
    const names = BLOCK_ALIASES[target.toLowerCase()] || [target];
    const ids = names
      .map((n) => bot.registry.blocksByName[n]?.id)
      .filter((id) => typeof id === 'number');
    if (!ids.length) {
      this.store.finishTask('error', `未识别方块 ${target}`);
      return { ok: false, error: `未识别方块: ${target}` };
    }

    const steps = [];
    for (let i = 0; i < count; i++) {
      steps.push({ text: `采集 ${target} (${i + 1}/${count})`, status: i === 0 ? 'active' : 'pending' });
    }
    this.store.setTask('mine', `采集 ${target} ×${count}`, steps);

    // Run asynchronously so HTTP call returns quickly
    (async () => {
      let mined = 0;
      try {
        for (let i = 0; i < count; i++) {
          if (this.stopToken !== token) return;
          const block = bot.findBlock({ matching: ids, maxDistance: 36 });
          if (!block) {
            this.store.emitEvent('task_done', `附近 36 格找不到更多 ${target}（已挖 ${mined} 个）`);
            break;
          }
          if (this.store.taskSteps[i]) this.store.taskSteps[i].status = 'active';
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
    const bot = this.getBot();
    const token = this._nextToken();
    const logNames = BLOCK_ALIASES.wood;
    const ids = logNames
      .map((n) => bot.registry.blocksByName[n]?.id)
      .filter((id) => typeof id === 'number');
    this.store.setTask('chop', `砍树补苗 ×${count}`, [
      { text: '寻找附近原木', status: 'active' },
      { text: '砍伐并补种树苗', status: 'pending' },
    ]);

    (async () => {
      let chopped = 0;
      let plantedSpot = null;
      let saplingName = null;
      try {
        for (let i = 0; i < count; i++) {
          if (this.stopToken !== token) return;
          const block = bot.findBlock({ matching: ids, maxDistance: 32 });
          if (!block) break;
          if (!plantedSpot) {
            const below = bot.blockAt(block.position.offset(0, -1, 0));
            if (below && (below.name.includes('dirt') || below.name.includes('grass'))) {
              plantedSpot = block.position.clone();
              saplingName = SAPLING_FOR_LOG[block.name] || 'oak_sapling';
            }
          }
          await bot.collectBlock.collect(block);
          chopped += 1;
        }
        // Replant sapling if we have one
        if (plantedSpot && saplingName) {
          const sap = bot.inventory.items().find((it) => it.name === saplingName || it.name.endsWith('_sapling'));
          if (sap) {
            try {
              await bot.equip(sap, 'hand');
              const ground = bot.blockAt(plantedSpot.offset(0, -1, 0));
              if (ground) await bot.placeBlock(ground, new Vec3(0, 1, 0));
            } catch {}
          }
        }
        if (this.stopToken === token) {
          this.store.finishTask('done', `已砍伐原木 ×${chopped}`);
        }
      } catch (err) {
        if (this.stopToken === token) this.store.finishTask('error', `砍树中断: ${err.message}`);
      }
    })();

    return { ok: true, message: `开始砍树补苗 ×${count}` };
  }

  async placeTorch() {
    const bot = this.getBot();
    const torch = bot.inventory.items().find((it) => it.name === 'torch');
    if (!torch) return { ok: false, error: '背包里没有火把' };
    try {
      await bot.equip(torch, 'hand');
      const ground = bot.blockAt(bot.entity.position.offset(0, -1, 0));
      if (!ground || ground.name === 'air') return { ok: false, error: '脚下不是实体方块' };
      await bot.placeBlock(ground, new Vec3(0, 1, 0));
      this.store.finishTask('done', '已插下一支火把');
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
    const chestBlock = bot.findBlock({
      matching: (b) => b && (b.name === 'chest' || b.name === 'barrel'),
      maxDistance: 16,
    });
    if (!chestBlock) return { ok: false, error: '附近 16 格找不到箱子或木桶' };
    try {
      await bot.pathfinder.goto(new goals.GoalNear(chestBlock.position.x, chestBlock.position.y, chestBlock.position.z, 2));
      const chest = await bot.openContainer(chestBlock);
      const keep = new Set(['torch', 'fishing_rod', 'shield', 'bread', 'cooked_beef', 'cooked_porkchop', 'cooked_chicken', 'cooked_salmon']);
      let moved = 0;
      for (const it of bot.inventory.items()) {
        if (keep.has(it.name) || it.name.includes('sword') || it.name.includes('pickaxe') || it.name.includes('axe')) continue;
        try {
          await chest.deposit(it.type, null, it.count);
          moved += it.count;
        } catch {}
      }
      chest.close();
      this.store.finishTask('done', `已向箱子存入 ${moved} 件物品`);
      return { ok: true, message: `已存入 ${moved} 件物品` };
    } catch (err) {
      return { ok: false, error: `存箱失败: ${err.message}` };
    }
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
    const bed = bot.findBlock({
      matching: (b) => b && bot.isABed(b),
      maxDistance: 20,
    });
    if (!bed) return { ok: false, error: '附近 20 格找不到床' };
    try {
      await bot.pathfinder.goto(new goals.GoalNear(bed.position.x, bed.position.y, bed.position.z, 2));
      await bot.sleep(bed);
      this.store.finishTask('done', '乖乖上床睡觉啦');
      return { ok: true, message: '晚安，我去睡觉啦' };
    } catch (err) {
      return { ok: false, error: `睡觉失败: ${err.message}` };
    }
  }

  async craftItem(itemName, count = 1) {
    const bot = this.getBot();
    const itemDef = bot.registry.itemsByName[itemName];
    if (!itemDef) return { ok: false, error: `未识别物品: ${itemName}` };
    const table = bot.findBlock({
      matching: (b) => b && b.name === 'crafting_table',
      maxDistance: 12,
    });
    try {
      const recipes = bot.recipesFor(itemDef.id, null, 1, table || null);
      if (!recipes.length) return { ok: false, error: `材料不足或缺少工作台，暂时无法合成 ${itemName}` };
      await bot.craft(recipes[0], Math.min(count, 8), table || null);
      this.store.finishTask('done', `已合成 ${itemName} ×${count}`);
      return { ok: true, message: `已合成 ${itemName}` };
    } catch (err) {
      return { ok: false, error: `合成失败: ${err.message}` };
    }
  }

  tickGuardAndAmbient() {
    const bot = this.getBot();
    if (!bot || !bot.entity) return;

    // 1. Guard nearby hostile mobs when guardEnabled & not sleeping (with 14-block leash)
    if (this.store.config.guardEnabled && !bot.isSleeping && this.mode !== 'mining') {
      const ownerInfo = this.store.findOwnerEntity(bot);
      const anchor = ownerInfo ? ownerInfo.entity.position : bot.entity.position;
      if (bot.pvp.target && ownerInfo && bot.entity.position.distanceTo(ownerInfo.entity.position) > 14) {
        bot.pvp.stop();
        bot.pathfinder.setGoal(new goals.GoalNear(anchor.x, anchor.y, anchor.z, 3));
        return;
      }
      let threat = null;
      let bestDist = 7.5;
      for (const ent of Object.values(bot.entities || {})) {
        if (!ent || !ent.position) continue;
        if (!HOSTILE_NAMES.has(ent.name || '')) continue;
        if (ent.name === 'creeper' && ent.position.distanceTo(bot.entity.position) < 3.0) continue;
        const d = ent.position.distanceTo(anchor);
        if (d < bestDist) {
          bestDist = d;
          threat = ent;
        }
      }
      if (threat && !bot.pvp.target) {
        const sword = bot.inventory.items().find((it) => it.name.includes('sword') || it.name.includes('axe'));
        if (sword) bot.equip(sword, 'hand').catch(() => {});
        bot.pvp.attack(threat);
        this.store.emitEvent('guard_engage', `发现 ${threat.name}，正在护卫！`);
      }
    }

    // 2. Auto-torch when dark and standing on solid block
    if (this.store.config.autoTorch && !this.store.activeTask) {
      const here = bot.blockAt(bot.entity.position);
      const below = bot.blockAt(bot.entity.position.offset(0, -1, 0));
      if (here && below && here.light !== undefined && here.light <= 6 && here.name === 'air' && below.boundingBox === 'block') {
        const torch = bot.inventory.items().find((it) => it.name === 'torch');
        if (torch) {
          this.placeTorch().catch(() => {});
        }
      }
    }

    // 3. Ambient state change events for 0ms local chatter
    const raining = Boolean(bot.isRaining);
    if (this.store.lastRainState === false && raining) {
      this.store.emitEvent('rain_start', '天开始下雨啦');
    }
    this.store.lastRainState = raining;

    const tod = Number(bot.time?.timeOfDay ?? 0);
    const isNight = tod >= 12541 && tod <= 23458;
    if (this.store.lastNightState === false && isNight) {
      this.store.emitEvent('night_fall', '天黑啦，注意刷怪');
    }
    this.store.lastNightState = isNight;
  }
}
