// Structured real-time state, event queue, command throttle, and v4.0 telemetry for the Mineflayer bot.

export const SAFE_ID_RE = /^[a-z0-9_]+$/;
export const SAFE_USER_RE = /^[A-Za-z0-9_]{1,16}$/;
export const VALID_COMPANION_MODES = new Set(['follow', 'free', 'base_keeper', 'miner', 'builder', 'guard']);

export function stripNs(id) {
  const s = String(id || '').trim().toLowerCase();
  return s.startsWith('minecraft:') ? s.slice(10) : s;
}

export function isSafeId(val) {
  return SAFE_ID_RE.test(String(val || ''));
}

export function isSafeUser(val) {
  return SAFE_USER_RE.test(String(val || ''));
}

export function sanitizeChatText(text) {
  const s = String(text || '').replace(/[\r\n]+/g, ' ').trim();
  if (!s || s.startsWith('/')) return '';
  return s.slice(0, 220);
}

export class BotStateStore {
  constructor(config = {}) {
    const modeRaw = String(config.companionMode || 'follow').toLowerCase();
    this.config = {
      owner: String(config.owner || '').trim(),
      guardEnabled: Boolean(config.guardEnabled ?? true),
      autoTorch: Boolean(config.autoTorch ?? true),
      autoSleep: Boolean(config.autoSleep ?? true),
      autoEat: Boolean(config.autoEat ?? true),
      skinVariant: String(config.skinVariant || 'mint_3d'),
      cpmEmotesEnabled: Boolean(config.cpmEmotesEnabled ?? true),
      survivalReflexes: Boolean(config.survivalReflexes ?? true),
      autonomousLife: Boolean(config.autonomousLife ?? true),
      autoCorpseRun: Boolean(config.autoCorpseRun ?? false),
      companionMode: VALID_COMPANION_MODES.has(modeRaw) ? modeRaw : 'follow',
    };
    this.lastDeathPos = null; // v6.0: { x, y, z, dimension, at }
    this.activeTask = null; // { name, detail, startedAt }
    this.taskSteps = [];    // [{ text, status: 'done'|'active'|'pending' }]
    this.planSteps = [];    // [{ id, action, args, title, status, retries, max_retries, error }]
    this.recentTasks = [];  // [{ text, name, status, at }]
    this.lastError = '';
    this.connected = false;
    this.events = [];
    this.nextEventId = 1;
    this.lastRainState = null;
    this.lastNightState = null;
    this.lastLowHpAt = 0;

    // v4.0 / v5.0 reflex stats, mood, chest index, and local waypoint cache
    this.reflexStats = {
      creeperDodges: 0,
      lavaEscapes: 0,
      deepDarkAvoids: 0,
      mlgSaves: 0,
      unstucks: 0,
      itemsCollected: 0,
      lastReflex: '',
    };
    this.inDeepDark = false;
    this.combatStyle = 'auto'; // 'auto' | 'melee' | 'ranged'
    this.combatStats = {
      kills: 0,
      crits: 0,
      bowShots: 0,
      fireballsDeflected: 0,
      totemSwaps: 0,
      shieldBreaks: 0,
      activeTactic: '',
      targetName: '',
      lastAttacker: '',
    };
    this.mood = {
      mood: 'cheerful', // cheerful | focused | worried | sleepy | proud
      energy: 88,
    };
    this.scannedChests = []; // persisted/pulled up to Python MemoryStore
    this._chestMap = new Map();
    this.waypoints = new Map();

    // Centralized command rate-limiter (>=125ms spacing prevents spam kicks / dropped blocks)
    this._cmdQueue = [];
    this._cmdBusy = false;
    this._lastCmdAt = 0;
    this.cmdMinIntervalMs = 125;
  }

  setMood(mood, energy = null) {
    const allowed = new Set(['cheerful', 'focused', 'worried', 'sleepy', 'proud']);
    if (allowed.has(mood)) this.mood.mood = mood;
    if (Number.isFinite(Number(energy))) {
      this.mood.energy = Math.max(0, Math.min(100, Math.round(Number(energy))));
    }
  }

  recordReflex(statKey, label) {
    if (statKey && statKey in this.reflexStats && typeof this.reflexStats[statKey] === 'number') {
      this.reflexStats[statKey] += 1;
    }
    this.reflexStats.lastReflex = String(label || statKey || '');
    if (statKey === 'creeperDodges' || statKey === 'lavaEscapes') {
      this.setMood('worried', Math.max(25, this.mood.energy - 8));
    }
  }

  recordCombat(statKey, label = '') {
    if (statKey && statKey in this.combatStats && typeof this.combatStats[statKey] === 'number') {
      this.combatStats[statKey] += 1;
    }
    if (label) this.reflexStats.lastReflex = String(label);
    if (statKey === 'kills' || statKey === 'fireballsDeflected') {
      this.setMood('proud', Math.min(100, this.mood.energy + 4));
    }
  }

  setWaypoint(name, wp) {
    const key = String(name || '').trim().toLowerCase();
    if (!key || !wp) return;
    this.waypoints.set(key, {
      name: String(name).trim(),
      x: Number(wp.x),
      y: Number(wp.y),
      z: Number(wp.z),
      dimension: String(wp.dimension || 'minecraft:overworld'),
      tag: String(wp.tag || ''),
      note: String(wp.note || ''),
      updated_at: Date.now(),
    });
  }

  getWaypoint(name) {
    return this.waypoints.get(String(name || '').trim().toLowerCase()) || null;
  }

  upsertScannedChest({ x, y, z, dimension = 'minecraft:overworld', kind = 'chest', label = '', items = [], pairX = null, pairZ = null }) {
    const ix = Math.floor(Number(x));
    const iy = Math.floor(Number(y));
    const iz = Math.floor(Number(z));
    if (!Number.isFinite(ix) || !Number.isFinite(iy) || !Number.isFinite(iz)) return;
    const dim = String(dimension || 'minecraft:overworld').toLowerCase();
    const hasPair = Number.isFinite(Number(pairX)) && Number.isFinite(Number(pairZ)) && pairX !== null && pairZ !== null;
    const keyX = hasPair ? Math.min(ix, Math.floor(Number(pairX))) : ix;
    const keyZ = hasPair ? Math.min(iz, Math.floor(Number(pairZ))) : iz;
    const key = `${dim}:${keyX},${iy},${keyZ}`;

    const totals = new Map();
    for (const it of Array.isArray(items) ? items : []) {
      if (!it || !it.name) continue;
      const n = stripNs(it.name);
      const c = Math.max(0, Math.floor(Number(it.count || 0)));
      if (n && c > 0) totals.set(n, (totals.get(n) || 0) + c);
    }
    const cleanItems = Array.from(totals.entries())
      .map(([name, count]) => ({ name, count }))
      .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));

    const prev = this._chestMap.get(key);
    const entry = {
      key,
      x: keyX,
      y: iy,
      z: keyZ,
      pairX: hasPair ? Math.max(ix, Math.floor(Number(pairX))) : prev?.pairX ?? null,
      pairZ: hasPair ? Math.max(iz, Math.floor(Number(pairZ))) : prev?.pairZ ?? null,
      dimension: dim,
      kind: String(kind || prev?.kind || 'chest'),
      label: String(label || prev?.label || ''),
      updated_at: Date.now() / 1000,
      items: cleanItems,
    };
    this._chestMap.set(key, entry);
    if (this._chestMap.size > 120) {
      const oldestKey = Array.from(this._chestMap.entries())
        .sort((a, b) => a[1].updated_at - b[1].updated_at)[0]?.[0];
      if (oldestKey) this._chestMap.delete(oldestKey);
    }
    this.scannedChests = Array.from(this._chestMap.values());
  }

  findChestsWithItem(itemName, dimFilter = null) {
    const target = stripNs(itemName);
    if (!target) return [];
    const hits = [];
    for (const ch of this._chestMap.values()) {
      if (dimFilter && ch.dimension !== String(dimFilter).toLowerCase()) continue;
      const match = ch.items.find((it) => stripNs(it.name) === target && it.count > 0);
      if (match) hits.push({ chest: ch, count: match.count });
    }
    return hits;
  }

  enqueueCommand(bot, cmd) {
    return new Promise((resolve) => {
      if (!bot || !cmd || typeof cmd !== 'string') {
        resolve(false);
        return;
      }
      this._cmdQueue.push({ bot, cmd, resolve });
      if (!this._cmdBusy) {
        this._drainCmdQueue();
      }
    });
  }

  async _drainCmdQueue() {
    this._cmdBusy = true;
    try {
      while (this._cmdQueue.length > 0) {
        const item = this._cmdQueue.shift();
        const elapsed = Date.now() - this._lastCmdAt;
        const waitMs = Math.max(0, this.cmdMinIntervalMs - elapsed);
        if (waitMs > 0) {
          await new Promise((r) => setTimeout(r, waitMs));
        }
        try {
          if (this.connected && item.bot && item.bot.entity) {
            item.bot.chat(item.cmd);
            this._lastCmdAt = Date.now();
            item.resolve(true);
          } else {
            item.resolve(false);
          }
        } catch {
          item.resolve(false);
        }
      }
    } finally {
      this._cmdBusy = false;
    }
  }

  emitEvent(kind, text, extra = {}) {
    this.events.push({
      id: this.nextEventId++,
      kind,
      text,
      at: Date.now(),
      ...extra,
    });
    if (this.events.length > 120) {
      this.events.splice(0, this.events.length - 120);
    }
  }

  getEventsSince(sinceId = 0) {
    return this.events.filter((e) => e.id > sinceId);
  }

  setTask(name, detail = '', steps = []) {
    this.activeTask = {
      name,
      detail,
      startedAt: Date.now(),
    };
    this.taskSteps = steps.length
      ? steps
      : [{ text: detail || name, status: 'active' }];
    this.setMood('focused');
  }

  finishTask(status = 'done', note = '') {
    if (this.activeTask) {
      this.recentTasks.unshift({
        text: note || this.activeTask.detail || this.activeTask.name,
        name: this.activeTask.name,
        status,
        at: Date.now(),
      });
      if (this.recentTasks.length > 14) {
        this.recentTasks.length = 14;
      }
    }
    this.activeTask = null;
    this.taskSteps = [];
    if (status === 'done') this.setMood('proud', Math.min(100, this.mood.energy + 6));
    else if (status === 'error') this.setMood('worried', Math.max(20, this.mood.energy - 10));
    else this.setMood('cheerful');
  }

  findOwnerEntity(bot) {
    if (!bot || !bot.players) return null;
    const ownerName = (this.config.owner || '').trim().toLowerCase();
    if (ownerName) {
      for (const [uname, p] of Object.entries(bot.players)) {
        if (uname.toLowerCase() === ownerName && p?.entity) {
          return { username: uname, entity: p.entity };
        }
      }
    }
    // Fallback: closest other player entity
    let best = null;
    let bestDist = Infinity;
    for (const [uname, p] of Object.entries(bot.players)) {
      if (uname.toLowerCase() === String(bot.username || '').toLowerCase() || !p?.entity) continue;
      const d = bot.entity.position.distanceTo(p.entity.position);
      if (d < bestDist) {
        bestDist = d;
        best = { username: uname, entity: p.entity };
      }
    }
    return best;
  }

  snapshot(bot) {
    const base = {
      connected: Boolean(this.connected && bot && bot.entity),
      username: bot?.username || '',
      hp: 0,
      maxHp: 20,
      food: 0,
      pos: null,
      dimension: '',
      timeOfDay: 0,
      isNight: false,
      isRaining: false,
      ownerName: this.config.owner || '',
      ownerDist: null,
      ownerPos: null,
      activeTask: this.activeTask,
      taskSteps: this.taskSteps,
      plan_steps: this.planSteps,
      recentTasks: this.recentTasks,
      inventory: new Array(36).fill(null),
      armor: new Array(4).fill(null),
      heldItem: null,
      offhand: null,
      nearbyMobs: [],
      nearbyPlayers: [],
      radar: { yaw: 0, range: 24, entities: [], points: [] },
      guardEnabled: this.config.guardEnabled,
      autoTorch: this.config.autoTorch,
      autoSleep: this.config.autoSleep,
      autoEat: this.config.autoEat,
      survivalReflexes: this.config.survivalReflexes,
      companionMode: this.config.companionMode,
      mode: this.config.companionMode,
      skinVariant: this.config.skinVariant,
      cpmEmotesEnabled: this.config.cpmEmotesEnabled,
      reflex_stats: { ...this.reflexStats },
      combat_stats: { ...this.combatStats },
      combatStyle: this.combatStyle,
      inDeepDark: Boolean(this.inDeepDark),
      mood: { ...this.mood },
      scannedChests: this.scannedChests.slice(-60),
      waypoints: Array.from(this.waypoints.values()),
      lastDeathPos: this.lastDeathPos,
      autoCorpseRun: Boolean(this.config.autoCorpseRun),
      lastError: this.lastError,
      lastEventId: this.nextEventId - 1,
    };

    if (!base.connected || !bot.entity) return base;

    const p = bot.entity.position;
    base.hp = Math.round((bot.health ?? 20) * 10) / 10;
    base.food = Math.round((bot.food ?? 20) * 10) / 10;
    base.pos = {
      x: Math.round(p.x * 10) / 10,
      y: Math.round(p.y * 10) / 10,
      z: Math.round(p.z * 10) / 10,
    };
    base.dimension = String(bot.game?.dimension || 'minecraft:overworld');
    base.timeOfDay = Number(bot.time?.timeOfDay ?? 0);
    base.isNight = base.timeOfDay >= 12541 && base.timeOfDay <= 23458;
    base.isRaining = Boolean(bot.isRaining);

    const ownerInfo = this.findOwnerEntity(bot);
    if (ownerInfo) {
      base.ownerName = ownerInfo.username;
      if (!this.config.owner) this.config.owner = ownerInfo.username;
      const op = ownerInfo.entity.position;
      base.ownerPos = {
        x: Math.round(op.x * 10) / 10,
        y: Math.round(op.y * 10) / 10,
        z: Math.round(op.z * 10) / 10,
      };
      base.ownerDist = Math.round(p.distanceTo(op) * 10) / 10;
    }

    const fmtItem = (item) =>
      item ? { name: item.name, displayName: item.displayName || item.name, count: item.count, slot: item.slot } : null;

    for (let i = 0; i < 36; i++) {
      const slotId = i < 27 ? i + 9 : i - 27 + 36;
      const it = bot.inventory?.slots?.[slotId] || null;
      base.inventory[i] = fmtItem(it);
    }
    for (let a = 0; a < 4; a++) {
      base.armor[a] = fmtItem(bot.inventory?.slots?.[5 + a] || null);
    }
    base.heldItem = fmtItem(bot.heldItem || null);
    base.offhand = fmtItem(bot.inventory?.slots?.[45] || null);

    const mobs = [];
    const players = [];
    for (const ent of Object.values(bot.entities || {})) {
      if (!ent || !ent.position || ent === bot.entity) continue;
      const d = p.distanceTo(ent.position);
      if (d > 20) continue;
      if (ent.type === 'player' && ent.username) {
        players.push({ name: ent.username, dist: Math.round(d * 10) / 10 });
      } else if (ent.type === 'hostile' || ent.type === 'mob') {
        mobs.push({ name: ent.name || ent.displayName || 'mob', type: ent.type, dist: Math.round(d * 10) / 10 });
      }
    }
    mobs.sort((a, b) => a.dist - b.dist);
    players.sort((a, b) => a.dist - b.dist);
    base.nearbyMobs = mobs.slice(0, 8);
    base.nearbyPlayers = players.slice(0, 8);

    // v5.0: 2D tactical radar snapshot (relative dx/dz, range 24m entities + 32m chests/waypoints)
    const radarEntities = [];
    const ownerLower = String(base.ownerName || this.config.owner || '').toLowerCase();
    for (const ent of Object.values(bot.entities || {})) {
      if (!ent || !ent.position || ent === bot.entity) continue;
      const dx = Math.round((ent.position.x - p.x) * 10) / 10;
      const dz = Math.round((ent.position.z - p.z) * 10) / 10;
      if (Math.hypot(dx, dz) > 24) continue;
      const nm = String(ent.name || ent.displayName || '').toLowerCase();
      let kind = '';
      if (ent.type === 'player' && ent.username) {
        kind = ent.username.toLowerCase() === ownerLower ? 'owner' : 'player';
      } else if (nm === 'warden') {
        kind = 'warden';
      } else if (nm === 'villager') {
        kind = 'villager';
      } else if (ent.type === 'hostile') {
        kind = 'hostile';
      } else if (ent.type === 'mob') {
        kind = 'passive';
      }
      if (kind) {
        radarEntities.push({ dx, dz, kind, name: ent.username || nm || kind });
      }
    }
    const radarPoints = [];
    const curDim = base.dimension.toLowerCase();
    for (const ch of this._chestMap.values()) {
      if (ch.dimension !== curDim) continue;
      const dx = Math.round((ch.x - p.x) * 10) / 10;
      const dz = Math.round((ch.z - p.z) * 10) / 10;
      if (Math.hypot(dx, dz) <= 32) {
        radarPoints.push({ dx, dz, kind: 'chest', label: ch.label || '箱子' });
      }
    }
    for (const wp of this.waypoints.values()) {
      if (String(wp.dimension || '').toLowerCase() !== curDim) continue;
      const dx = Math.round((wp.x - p.x) * 10) / 10;
      const dz = Math.round((wp.z - p.z) * 10) / 10;
      if (Math.hypot(dx, dz) <= 32) {
        radarPoints.push({ dx, dz, kind: 'waypoint', label: wp.name });
      }
    }
    base.radar = {
      yaw: Math.round(Number(bot.entity.yaw || 0) * 1000) / 1000,
      range: 24,
      entities: radarEntities.slice(0, 32),
      points: radarPoints.slice(0, 20),
    };

    return base;
  }
}
