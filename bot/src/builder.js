// Dual-mode schematic & blueprint builder for Mineflayer companion bot:
// - mode: 'precise' (exact /setblock with full facing/state/redstone props; optional material consumption)
// - mode: 'survival' (pure survival walk & bot.placeBlock hand-placing)

import pkgPathfinder from 'mineflayer-pathfinder';
import { Vec3 } from 'vec3';

const { goals } = pkgPathfinder;

const BLOCK_ITEM_OVERRIDES = {
  redstone_wire: 'redstone',
  wall_torch: 'torch',
  redstone_wall_torch: 'redstone_torch',
  soul_wall_torch: 'soul_torch',
  tripwire: 'string',
  piston_head: 'piston',
  carrots: 'carrot',
  potatoes: 'potato',
  beetroots: 'beetroot_seeds',
  wheat: 'wheat_seeds',
  water: null, // fluids don't delete buckets in survival-lite deduction
  lava: null,
};

function stripNs(id) {
  const s = String(id || '').trim().toLowerCase();
  return s.startsWith('minecraft:') ? s.slice(10) : s;
}

function blockToItem(blockId) {
  const bid = stripNs(blockId);
  if (bid in BLOCK_ITEM_OVERRIDES) return BLOCK_ITEM_OVERRIDES[bid];
  if (bid.endsWith('_wall_sign')) return bid.replace('_wall_sign', '_sign');
  if (bid.endsWith('_wall_hanging_sign')) return bid.replace('_wall_hanging_sign', '_hanging_sign');
  if (bid.endsWith('_wall_torch')) return bid.replace('_wall_torch', '_torch');
  return bid;
}

function formatBlockState(blockId, props) {
  const bid = stripNs(blockId);
  if (!props || typeof props !== 'object') return `minecraft:${bid}`;
  const parts = Object.entries(props)
    .filter(([, v]) => v !== '' && v !== null && v !== undefined)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([k, v]) => `${k}=${v}`);
  return parts.length ? `minecraft:${bid}[${parts.join(',')}]` : `minecraft:${bid}`;
}

export class BlueprintBuilder {
  constructor(getBot, store) {
    this.getBot = getBot;
    this.store = store;
    this.job = null;
    this.runToken = 0;
    this.state = {
      status: 'idle', // idle | building | paused | missing_materials | done | error | cancelled
      jobId: '',
      name: '',
      mode: 'precise',
      consumeMaterials: true,
      origin: null,
      rotation: 0,
      totalBlocks: 0,
      placedBlocks: 0,
      skippedBlocks: 0,
      currentIndex: 0,
      currentLayer: 0,
      totalLayers: 0,
      delayMs: 120,
      missingItem: '',
      lastMessage: '',
      startedAt: 0,
    };
    this.lastMilestone = 0;
  }

  _sleep(ms) {
    return new Promise((r) => setTimeout(r, ms));
  }

  getStatus() {
    return { ...this.state };
  }

  start(payload = {}) {
    const bot = this.getBot();
    if (!bot || !bot.entity) {
      return { ok: false, error: '实体伙伴尚未连接进游戏' };
    }
    const blocks = Array.isArray(payload.blocks) ? payload.blocks : [];
    if (!blocks.length) {
      return { ok: false, error: '蓝图方块列表为空' };
    }

    const originRaw = payload.origin || {};
    const origin = {
      x: Math.floor(Number.isFinite(Number(originRaw.x)) ? Number(originRaw.x) : bot.entity.position.x + 2),
      y: Math.floor(Number.isFinite(Number(originRaw.y)) ? Number(originRaw.y) : bot.entity.position.y),
      z: Math.floor(Number.isFinite(Number(originRaw.z)) ? Number(originRaw.z) : bot.entity.position.z + 2),
    };
    const startIdx = Math.max(0, Math.min(blocks.length, Number(payload.startIndex || 0)));
    const mode = payload.mode === 'survival' ? 'survival' : 'precise';
    const consumeMaterials = payload.consumeMaterials !== false;
    const delayMs = Math.max(40, Math.min(600, Number(payload.delayMs || 120)));

    this.runToken += 1;
    this.job = {
      jobId: String(payload.jobId || `build_${Date.now()}`),
      name: String(payload.name || '未命名蓝图'),
      blocks,
      origin,
      rotation: Number(payload.rotation || 0),
      totalLayers: Math.max(1, Number(payload.totalLayers || 1)),
      mode,
      consumeMaterials,
      delayMs,
    };
    this.lastMilestone = Math.floor((startIdx / blocks.length) * 4);
    this.state = {
      status: 'building',
      jobId: this.job.jobId,
      name: this.job.name,
      mode,
      consumeMaterials,
      origin,
      rotation: this.job.rotation,
      totalBlocks: blocks.length,
      placedBlocks: Number(payload.placedBlocks || startIdx),
      skippedBlocks: Number(payload.skippedBlocks || 0),
      currentIndex: startIdx,
      currentLayer: Number(blocks[startIdx]?.y || 0),
      totalLayers: this.job.totalLayers,
      delayMs,
      missingItem: '',
      lastMessage: `正在建造「${this.job.name}」`,
      startedAt: Date.now(),
    };
    this.store.setTask('build', `建造：${this.job.name} (0/${blocks.length})`, [
      { text: `${mode === 'precise' ? '精准伴建' : '纯生存手摆'} · ${consumeMaterials ? '真实耗材' : '免耗材'}`, status: 'done' },
      { text: `施工中 ${startIdx}/${blocks.length}`, status: 'active' },
    ]);
    this._runLoop(this.runToken).catch((err) => {
      this.state.status = 'error';
      this.state.lastMessage = `建造异常: ${err.message}`;
      this.store.emitEvent('build_error', this.state.lastMessage);
    });
    return { ok: true, message: `已开始建造「${this.job.name}」（共 ${blocks.length} 块）`, status: this.getStatus() };
  }

  pause() {
    if (this.state.status !== 'building') {
      return { ok: false, error: '当前没有进行中的建造任务' };
    }
    this.runToken += 1;
    this.state.status = 'paused';
    this.state.lastMessage = `已暂停于 ${this.state.currentIndex}/${this.state.totalBlocks}`;
    this.store.finishTask('paused', this.state.lastMessage);
    return { ok: true, message: this.state.lastMessage, status: this.getStatus() };
  }

  resume() {
    if (!this.job || !['paused', 'missing_materials'].includes(this.state.status)) {
      return { ok: false, error: '没有可恢复的建造任务' };
    }
    this.runToken += 1;
    this.state.status = 'building';
    this.state.missingItem = '';
    this.state.lastMessage = `继续建造「${this.job.name}」`;
    this.store.setTask('build', `建造：${this.job.name} (${this.state.currentIndex}/${this.state.totalBlocks})`, [
      { text: `从第 ${this.state.currentIndex} 块恢复施工`, status: 'active' },
    ]);
    this._runLoop(this.runToken).catch((err) => {
      this.state.status = 'error';
      this.state.lastMessage = `建造异常: ${err.message}`;
      this.store.emitEvent('build_error', this.state.lastMessage);
    });
    return { ok: true, message: this.state.lastMessage, status: this.getStatus() };
  }

  cancel() {
    this.runToken += 1;
    if (!this.job && this.state.status === 'idle') {
      return { ok: true, message: '当前无建造任务', status: this.getStatus() };
    }
    this.state.status = 'cancelled';
    this.state.lastMessage = '已取消建造';
    this.store.finishTask('cancelled', `已取消建造「${this.state.name}」`);
    this.job = null;
    return { ok: true, message: '已取消建造任务', status: this.getStatus() };
  }

  async _pullItemFromNearbyChest(bot, itemName) {
    const chestBlock = bot.findBlock({
      matching: (b) => b && (b.name === 'chest' || b.name === 'barrel' || b.name === 'trapped_chest'),
      maxDistance: 16,
    });
    if (!chestBlock) return false;
    try {
      await bot.pathfinder.goto(new goals.GoalNear(chestBlock.position.x, chestBlock.position.y, chestBlock.position.z, 2.5));
      const chest = await bot.openContainer(chestBlock);
      const itemDef = bot.registry.itemsByName[itemName];
      let pulled = false;
      if (itemDef) {
        const match = chest.containerItems().find((it) => it.type === itemDef.id);
        if (match) {
          await chest.withdraw(match.type, null, Math.min(64, match.count));
          pulled = true;
        }
      }
      chest.close();
      return pulled;
    } catch {
      return false;
    }
  }

  async _ensureItem(bot, itemName) {
    if (!itemName) return { ok: true, item: null };
    const existing = bot.inventory.items().find((it) => it.name === itemName);
    if (existing) return { ok: true, item: existing };
    const pulled = await this._pullItemFromNearbyChest(bot, itemName);
    if (pulled) {
      const refetched = bot.inventory.items().find((it) => it.name === itemName);
      if (refetched) return { ok: true, item: refetched };
    }
    return { ok: false, item: null };
  }

  async _findRefFace(bot, pos) {
    const offsets = [
      new Vec3(0, -1, 0),
      new Vec3(0, 1, 0),
      new Vec3(1, 0, 0),
      new Vec3(-1, 0, 0),
      new Vec3(0, 0, 1),
      new Vec3(0, 0, -1),
    ];
    for (const off of offsets) {
      const ref = bot.blockAt(pos.plus(off));
      if (ref && ref.name !== 'air' && ref.name !== 'cave_air' && ref.name !== 'water' && ref.name !== 'lava') {
        return { ref, face: off.scaled(-1) };
      }
    }
    return null;
  }

  async _runLoop(token) {
    const bot = this.getBot();
    const job = this.job;
    if (!bot || !job) return;

    while (token === this.runToken && this.state.currentIndex < job.blocks.length) {
      if (!this.store.connected || !bot.entity) {
        this.state.status = 'paused';
        this.state.lastMessage = '连接断开，建造已自动暂停保存进度';
        return;
      }

      const idx = this.state.currentIndex;
      const b = job.blocks[idx];
      const wx = job.origin.x + Number(b.x);
      const wy = job.origin.y + Number(b.y);
      const wz = job.origin.z + Number(b.z);
      const targetPos = new Vec3(wx, wy, wz);
      const bid = stripNs(b.id);
      this.state.currentLayer = Number(b.y);

      // Skip if identical block already exists at target
      const existing = bot.blockAt(targetPos);
      if (existing && stripNs(existing.name) === bid) {
        this.state.skippedBlocks += 1;
        this.state.currentIndex += 1;
        continue;
      }

      if (job.mode === 'precise') {
        // Optional material check & deduction (real survival feel!)
        if (job.consumeMaterials) {
          const itemId = blockToItem(bid);
          if (itemId) {
            const has = await this._ensureItem(bot, itemId);
            if (!has.ok) {
              this.state.status = 'missing_materials';
              this.state.missingItem = itemId;
              this.state.lastMessage = `缺少材料：${itemId}（放进我背包或附近箱子后点继续）`;
              this.store.emitEvent('build_missing', `建造暂停啦，背包和附近箱子里缺 ${itemId}！`);
              return;
            }
            bot.chat(`/clear ${bot.username} minecraft:${itemId} 1`);
          }
        }

        // Occasionally swing arm / look toward target for lively companion feel
        if (idx % 6 === 0) {
          bot.lookAt(targetPos.offset(0.5, 0.5, 0.5), true).catch(() => {});
          try { bot.swingArm('right'); } catch {}
        }
        if (idx % 24 === 0) {
          const dist = bot.entity.position.distanceTo(targetPos);
          if (dist > 14 && dist < 48) {
            bot.pathfinder.setGoal(new goals.GoalNear(wx, wy, wz, 4));
          }
        }

        const cmdState = formatBlockState(bid, b.props);
        bot.chat(`/setblock ${wx} ${wy} ${wz} ${cmdState} replace`);
        this.state.placedBlocks += 1;
        this.state.currentIndex += 1;
      } else {
        // Pure survival hand-place mode
        const itemId = blockToItem(bid);
        if (itemId) {
          const has = await this._ensureItem(bot, itemId);
          if (!has.ok) {
            this.state.status = 'missing_materials';
            this.state.missingItem = itemId;
            this.state.lastMessage = `纯生存建造缺少材料：${itemId}`;
            this.store.emitEvent('build_missing', `纯生存建造缺 ${itemId} 啦，帮我放箱子里！`);
            return;
          }
          try { await bot.equip(has.item, 'hand'); } catch {}
        }
        try {
          const dist = bot.entity.position.distanceTo(targetPos);
          if (dist > 4.2) {
            await bot.pathfinder.goto(new goals.GoalNear(wx, wy, wz, 3.2));
          }
          const rf = await this._findRefFace(bot, targetPos);
          if (rf) {
            await bot.placeBlock(rf.ref, rf.face);
            this.state.placedBlocks += 1;
          } else {
            this.state.skippedBlocks += 1;
          }
        } catch {
          this.state.skippedBlocks += 1;
        }
        this.state.currentIndex += 1;
      }

      // Milestone progress update
      if (this.state.currentIndex % 15 === 0) {
        this.store.setTask('build', `建造：${job.name} (${this.state.currentIndex}/${job.blocks.length})`, [
          { text: `第 ${this.state.currentLayer + 1}/${job.totalLayers} 层`, status: 'done' },
          { text: `进度 ${this.state.currentIndex}/${job.blocks.length}`, status: 'active' },
        ]);
      }
      const quarter = Math.floor((this.state.currentIndex / job.blocks.length) * 4);
      if (quarter > this.lastMilestone && quarter < 4) {
        this.lastMilestone = quarter;
        this.store.emitEvent('build_milestone', `「${job.name}」已经建好 ${quarter * 25}% 啦！`);
      }

      await this._sleep(job.delayMs);
    }

    if (token === this.runToken && this.state.currentIndex >= job.blocks.length) {
      this.state.status = 'done';
      this.state.lastMessage = `「${job.name}」建造完成！放置 ${this.state.placedBlocks} 块（跳过 ${this.state.skippedBlocks} 块）`;
      this.store.finishTask('done', this.state.lastMessage);
      this.store.emitEvent('build_done', this.state.lastMessage);
    }
  }
}
