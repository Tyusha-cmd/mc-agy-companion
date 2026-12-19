// Dual-mode schematic & blueprint builder for Mineflayer companion bot:
// - mode: 'precise' (exact /setblock with validated IDs/props + >=125ms command throttle; optional real material consumption)
// - mode: 'survival' (pure survival walk, hitbox step-aside & bot.placeBlock hand-placing)

import pkgPathfinder from 'mineflayer-pathfinder';
import { Vec3 } from 'vec3';
import { isSafeId, isSafeUser, stripNs } from './state.js';
import { withdrawFromIndexedOrNearby } from './crafting.js';

const { goals } = pkgPathfinder;

const DOUBLE_PLANTS = new Set([
  'tall_grass',
  'large_fern',
  'sunflower',
  'lilac',
  'rose_bush',
  'peony',
  'tall_seagrass',
  'pitcher_plant',
]);

const BLOCK_ITEM_OVERRIDES = {
  redstone_wire: 'redstone',
  wall_torch: 'torch',
  redstone_wall_torch: 'redstone_torch',
  soul_wall_torch: 'soul_torch',
  tripwire: 'string',
  piston_head: null, // placed automatically by piston extension
  moving_piston: null,
  carrots: 'carrot',
  potatoes: 'potato',
  beetroots: 'beetroot_seeds',
  wheat: 'wheat_seeds',
  melon_stem: 'melon_seeds',
  pumpkin_stem: 'pumpkin_seeds',
  attached_melon_stem: 'melon_seeds',
  attached_pumpkin_stem: 'pumpkin_seeds',
  sweet_berry_bush: 'sweet_berries',
  bamboo_sapling: 'bamboo',
  cocoa: 'cocoa_beans',
  wall_sign: 'oak_sign',
  water: null,
  flowing_water: null,
  lava: null,
  flowing_lava: null,
  bubble_column: null,
  fire: null,
  soul_fire: null,
  frosted_ice: null,
  powder_snow: 'powder_snow_bucket',
};

const TRANSIENT_PROPS = new Set(['waterlogged', 'powered', 'lit', 'distance', 'persistent', 'age', 'stage', 'moisture']);

function blockToItem(blockId) {
  const bid = stripNs(blockId);
  if (bid in BLOCK_ITEM_OVERRIDES) return BLOCK_ITEM_OVERRIDES[bid];
  if (bid.endsWith('_wall_sign')) return bid.replace('_wall_sign', '_sign');
  if (bid.endsWith('_wall_hanging_sign')) return bid.replace('_wall_hanging_sign', '_hanging_sign');
  if (bid.endsWith('_wall_banner')) return bid.replace('_wall_banner', '_banner');
  if (bid.endsWith('_wall_torch')) return bid.replace('_wall_torch', '_torch');
  return bid;
}

function getDeductionCount(bid, props) {
  const p = props && typeof props === 'object' ? props : {};
  if (p.half === 'upper' && (bid.includes('door') || DOUBLE_PLANTS.has(bid))) return 0;
  if (p.part === 'head' && bid.includes('bed')) return 0;
  if (bid === 'piston_head' || bid === 'moving_piston') return 0;
  if (p.type === 'double' && bid.includes('slab')) return 2;
  return 1;
}

function formatBlockState(blockId, props) {
  const bid = stripNs(blockId);
  if (!isSafeId(bid)) return null;
  if (!props || typeof props !== 'object') return `minecraft:${bid}`;
  const parts = [];
  for (const [k, v] of Object.entries(props).sort(([a], [b]) => a.localeCompare(b))) {
    if (v === '' || v === null || v === undefined) continue;
    const ks = String(k).trim().toLowerCase();
    const vs = String(v).trim().toLowerCase();
    if (!isSafeId(ks) || !isSafeId(vs)) return null;
    parts.push(`${ks}=${vs}`);
  }
  return parts.length ? `minecraft:${bid}[${parts.join(',')}]` : `minecraft:${bid}`;
}

function propsMatchExisting(existingBlock, expectedProps) {
  if (!expectedProps || typeof expectedProps !== 'object') return true;
  const entries = Object.entries(expectedProps).filter(([, v]) => v !== '' && v !== null && v !== undefined);
  if (!entries.length) return true;
  let actual = {};
  try {
    actual = existingBlock.getProperties?.() || {};
  } catch {
    return false;
  }
  for (const [k, v] of entries) {
    if (TRANSIENT_PROPS.has(k) && !(k in actual)) continue;
    if (!(k in actual)) return false;
    if (String(actual[k]).toLowerCase() !== String(v).toLowerCase()) return false;
  }
  return true;
}

function safeInt(val, fallback = 0) {
  const n = Number(val);
  return Number.isFinite(n) ? Math.floor(n) : fallback;
}

function overlapsBotHitbox(bot, targetPos) {
  if (!bot || !bot.entity) return false;
  const bp = bot.entity.position;
  // Bot hitbox approx 0.6 wide x 1.8 tall centered at (bp.x, bp.y..bp.y+1.8, bp.z)
  const bx0 = bp.x - 0.35;
  const bx1 = bp.x + 0.35;
  const bz0 = bp.z - 0.35;
  const bz1 = bp.z + 0.35;
  const by0 = bp.y;
  const by1 = bp.y + 1.8;

  const tx0 = targetPos.x;
  const tx1 = targetPos.x + 1;
  const tz0 = targetPos.z;
  const tz1 = targetPos.z + 1;
  const ty0 = targetPos.y;
  const ty1 = targetPos.y + 1;

  return bx0 < tx1 && bx1 > tx0 && bz0 < tz1 && bz1 > tz0 && by0 < ty1 && by1 > ty0;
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
      failedBlocks: 0,
      currentIndex: 0,
      currentLayer: 0,
      totalLayers: 0,
      delayMs: 140,
      etaSec: 0,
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
    const out = { ...this.state };
    if (out.status === 'building' && out.totalBlocks > out.currentIndex) {
      const rem = out.totalBlocks - out.currentIndex;
      const perBlockSec = Math.max(0.14, (out.delayMs + (out.consumeMaterials ? 130 : 20)) / 1000);
      out.etaSec = Math.ceil(rem * perBlockSec);
    } else {
      out.etaSec = 0;
    }
    return out;
  }

  handleDisconnect() {
    if (this.state.status === 'building') {
      this.runToken += 1;
      this.state.status = 'paused';
      this.state.lastMessage = '连接断开，建造已自动暂停保存进度';
      this.store.finishTask('paused', this.state.lastMessage);
    }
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
    const ox = Number(originRaw.x);
    const oy = Number(originRaw.y);
    const oz = Number(originRaw.z);
    const origin = {
      x: Math.floor(Number.isFinite(ox) ? ox : bot.entity.position.x + 2),
      y: Math.floor(Number.isFinite(oy) ? oy : bot.entity.position.y),
      z: Math.floor(Number.isFinite(oz) ? oz : bot.entity.position.z + 2),
    };
    const startIdx = Math.max(0, Math.min(blocks.length, safeInt(payload.startIndex, 0)));
    const mode = payload.mode === 'survival' ? 'survival' : 'precise';
    const consumeMaterials = payload.consumeMaterials !== false;
    const delayMs = Math.max(120, Math.min(600, safeInt(payload.delayMs, 140)));
    const totalLayers = Math.max(1, safeInt(payload.totalLayers, 1));
    const rotation = ((Math.floor(safeInt(payload.rotation, 0) / 90) * 90) % 360 + 360) % 360;

    this.runToken += 1;
    const token = this.runToken;
    this.job = {
      jobId: String(payload.jobId || `build_${Date.now()}`),
      name: String(payload.name || '未命名蓝图').slice(0, 48),
      blocks,
      origin,
      rotation,
      totalLayers,
      mode,
      consumeMaterials,
      delayMs,
    };
    this.lastMilestone = Math.floor((startIdx / blocks.length) * 4);
    const firstLayer = startIdx < blocks.length
      ? safeInt(blocks[startIdx]?.y, 0)
      : safeInt(blocks[blocks.length - 1]?.y, 0);

    this.state = {
      status: 'building',
      jobId: this.job.jobId,
      name: this.job.name,
      mode,
      consumeMaterials,
      origin,
      rotation,
      totalBlocks: blocks.length,
      placedBlocks: Math.max(0, safeInt(payload.placedBlocks, 0)),
      skippedBlocks: Math.max(0, safeInt(payload.skippedBlocks, 0)),
      failedBlocks: 0,
      currentIndex: startIdx,
      currentLayer: firstLayer,
      totalLayers,
      delayMs,
      etaSec: 0,
      missingItem: '',
      lastMessage: `正在建造「${this.job.name}」`,
      startedAt: Date.now(),
    };
    this.store.setTask('build', `建造：${this.job.name} (${startIdx}/${blocks.length})`, [
      { text: `${mode === 'precise' ? '精准伴建' : '纯生存手摆'} · ${consumeMaterials ? '真实耗材' : '免耗材'}`, status: 'done' },
      { text: `施工中 ${startIdx}/${blocks.length}`, status: 'active' },
    ]);
    this._runLoop(token).catch((err) => {
      if (token !== this.runToken) return;
      this.state.status = 'error';
      this.state.lastMessage = `建造异常: ${err?.message || err}`;
      this.store.finishTask('error', this.state.lastMessage);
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
    const token = this.runToken;
    this.state.status = 'building';
    this.state.missingItem = '';
    this.state.lastMessage = `继续建造「${this.job.name}」`;
    this.store.setTask('build', `建造：${this.job.name} (${this.state.currentIndex}/${this.state.totalBlocks})`, [
      { text: `从第 ${this.state.currentIndex} 块恢复施工`, status: 'active' },
    ]);
    this._runLoop(token).catch((err) => {
      if (token !== this.runToken) return;
      this.state.status = 'error';
      this.state.lastMessage = `建造异常: ${err?.message || err}`;
      this.store.finishTask('error', this.state.lastMessage);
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

  async _ensureItem(bot, itemName, needQty = 1, token = this.runToken) {
    if (!itemName || needQty <= 0) return { ok: true, item: null };
    if (!isSafeId(itemName)) return { ok: false, item: null };

    const countHave = () =>
      (bot.inventory?.items() || [])
        .filter((it) => stripNs(it.name) === itemName)
        .reduce((acc, it) => acc + Number(it.count || 0), 0);

    if (countHave() < needQty) {
      if (token !== this.runToken) return { ok: false, item: null };
      await withdrawFromIndexedOrNearby(bot, this.store, itemName, Math.max(needQty, 64), 16);
    }

    if (token !== this.runToken) return { ok: false, item: null };
    if (countHave() >= needQty) {
      const refetched = (bot.inventory?.items() || []).find((it) => stripNs(it.name) === itemName);
      return { ok: true, item: refetched || null };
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
      if (ref && ref.name !== 'air' && ref.name !== 'cave_air' && ref.name !== 'void_air' && ref.name !== 'water' && ref.name !== 'lava') {
        return { ref, face: off.scaled(-1) };
      }
    }
    return null;
  }

  async _stepAsideFrom(bot, targetPos) {
    const bp = bot.entity.position;
    const dirs = [
      new Vec3(1.5, 0, 0),
      new Vec3(-1.5, 0, 0),
      new Vec3(0, 0, 1.5),
      new Vec3(0, 0, -1.5),
    ];
    for (const d of dirs) {
      const cand = targetPos.offset(0.5, 0, 0.5).plus(d);
      const blk = bot.blockAt(new Vec3(Math.floor(cand.x), Math.floor(cand.y), Math.floor(cand.z)));
      if (blk && blk.boundingBox === 'empty') {
        try {
          await bot.pathfinder.goto(new goals.GoalNear(cand.x, bp.y, cand.z, 0.8));
          return true;
        } catch {}
      }
    }
    // Fallback jump out of vertical overlap
    try {
      bot.setControlState('jump', true);
      await this._sleep(260);
    } finally {
      try { bot.setControlState('jump', false); } catch {}
    }
    return false;
  }

  async _runLoop(token) {
    const bot = this.getBot();
    const job = this.job;
    if (!bot || !job) return;

    while (token === this.runToken && this.state.currentIndex < job.blocks.length) {
      if (!this.store.connected || !bot.entity) {
        this.state.status = 'paused';
        this.state.lastMessage = '连接断开，建造已自动暂停保存进度';
        this.store.finishTask('paused', this.state.lastMessage);
        return;
      }

      const idx = this.state.currentIndex;
      const b = job.blocks[idx];
      const wx = job.origin.x + safeInt(b.x, 0);
      const wy = job.origin.y + safeInt(b.y, 0);
      const wz = job.origin.z + safeInt(b.z, 0);
      const targetPos = new Vec3(wx, wy, wz);
      const bid = stripNs(b.id);
      this.state.currentLayer = safeInt(b.y, 0);

      if (!isSafeId(bid)) {
        this.state.failedBlocks += 1;
        this.state.skippedBlocks += 1;
        this.state.currentIndex += 1;
        continue;
      }

      // Skip ONLY when both block ID AND explicit blockstate properties match
      const existing = bot.blockAt(targetPos);
      if (existing && stripNs(existing.name) === bid && propsMatchExisting(existing, b.props)) {
        this.state.skippedBlocks += 1;
        this.state.currentIndex += 1;
        continue;
      }

      if (job.mode === 'precise') {
        const cmdState = formatBlockState(bid, b.props);
        if (!cmdState) {
          this.state.failedBlocks += 1;
          this.state.skippedBlocks += 1;
          this.state.currentIndex += 1;
          continue;
        }

        if (job.consumeMaterials) {
          const itemId = blockToItem(bid);
          const deductQty = getDeductionCount(bid, b.props);
          if (itemId && deductQty > 0) {
            const has = await this._ensureItem(bot, itemId, deductQty, token);
            if (token !== this.runToken) return;
            if (!has.ok) {
              this.state.status = 'missing_materials';
              this.state.missingItem = itemId;
              this.state.lastMessage = `缺少材料：${itemId}（放进我背包或附近箱子后点继续）`;
              this.store.emitEvent('build_missing', `建造暂停啦，背包和附近箱子里缺 ${itemId}！`);
              return;
            }
            if (!isSafeUser(bot.username)) {
              throw new Error(`非法 bot 用户名: ${bot.username}`);
            }
            await this.store.enqueueCommand(bot, `/clear ${bot.username} minecraft:${itemId} ${deductQty}`);
          }
        }

        if (token !== this.runToken) return;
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

        await this.store.enqueueCommand(bot, `/setblock ${wx} ${wy} ${wz} ${cmdState} replace`);
        this.state.placedBlocks += 1;
        this.state.currentIndex += 1;
      } else {
        // Pure survival hand-place mode
        const itemId = blockToItem(bid);
        const deductQty = getDeductionCount(bid, b.props);
        if (itemId && deductQty > 0) {
          const has = await this._ensureItem(bot, itemId, deductQty, token);
          if (token !== this.runToken) return;
          if (!has.ok) {
            this.state.status = 'missing_materials';
            this.state.missingItem = itemId;
            this.state.lastMessage = `纯生存建造缺少材料：${itemId}`;
            this.store.emitEvent('build_missing', `纯生存建造缺 ${itemId} 啦，帮我放箱子里！`);
            return;
          }
          try {
            await bot.equip(has.item, 'hand');
          } catch (eqErr) {
            this.state.failedBlocks += 1;
            this.state.lastMessage = `手持 ${itemId} 失败: ${eqErr?.message || eqErr}`;
            this.store.emitEvent('build_error', this.state.lastMessage);
            this.state.currentIndex += 1;
            continue;
          }
        }

        try {
          if (overlapsBotHitbox(bot, targetPos)) {
            await this._stepAsideFrom(bot, targetPos);
          }
          const dist = bot.entity.position.distanceTo(targetPos);
          if (dist > 4.2) {
            await bot.pathfinder.goto(new goals.GoalNear(wx, wy, wz, 3.2));
          }
          if (token !== this.runToken) return;
          await bot.lookAt(targetPos.offset(0.5, 0.5, 0.5), true).catch(() => {});
          const rf = await this._findRefFace(bot, targetPos);
          if (rf) {
            await bot.placeBlock(rf.ref, rf.face);
            this.state.placedBlocks += 1;
          } else {
            this.state.failedBlocks += 1;
            this.state.skippedBlocks += 1;
            this.state.lastMessage = `无法放置 ${bid} @ (${wx},${wy},${wz})：缺少依附面`;
          }
        } catch (placeErr) {
          this.state.failedBlocks += 1;
          this.state.skippedBlocks += 1;
          this.state.lastMessage = `放置 ${bid} 失败: ${placeErr?.message || placeErr}`;
        }
        this.state.currentIndex += 1;
      }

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
      this.state.etaSec = 0;
      const failNote = this.state.failedBlocks ? `，失败 ${this.state.failedBlocks} 块` : '';
      this.state.lastMessage = `「${job.name}」建造完成！放置 ${this.state.placedBlocks} 块（跳过 ${this.state.skippedBlocks} 块${failNote}）`;
      this.store.finishTask('done', this.state.lastMessage);
      this.store.emitEvent('build_done', this.state.lastMessage);
    }
  }
}
