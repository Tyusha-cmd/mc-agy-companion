// Structured real-time state & event queue for the Mineflayer companion bot.

export class BotStateStore {
  constructor(config = {}) {
    this.config = {
      owner: config.owner || '',
      guardEnabled: Boolean(config.guardEnabled ?? true),
      autoTorch: Boolean(config.autoTorch ?? true),
      autoSleep: Boolean(config.autoSleep ?? true),
      autoEat: Boolean(config.autoEat ?? true),
      skinVariant: config.skinVariant || 'mint_3d',
      cpmEmotesEnabled: Boolean(config.cpmEmotesEnabled ?? true),
    };
    this.activeTask = null; // { id, name, detail, startedAt }
    this.taskSteps = [];    // [{ text, status: 'done'|'active'|'pending' }]
    this.recentTasks = [];  // [{ text, status, at }]
    this.lastError = '';
    this.connected = false;
    this.events = [];
    this.nextEventId = 1;
    this.lastRainState = null;
    this.lastNightState = null;
    this.lastLowHpAt = 0;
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
      if (uname === bot.username || !p?.entity) continue;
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
      recentTasks: this.recentTasks,
      inventory: new Array(36).fill(null),
      armor: new Array(4).fill(null),
      heldItem: null,
      offhand: null,
      nearbyMobs: [],
      nearbyPlayers: [],
      guardEnabled: this.config.guardEnabled,
      autoTorch: this.config.autoTorch,
      autoSleep: this.config.autoSleep,
      autoEat: this.config.autoEat,
      skinVariant: this.config.skinVariant,
      cpmEmotesEnabled: this.config.cpmEmotesEnabled,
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

    // Main inventory (slots 9..44 -> 0..35, with hotbar 36..44 placed in 27..35)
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

    // Nearby mobs & players within 20 blocks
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

    return base;
  }
}
