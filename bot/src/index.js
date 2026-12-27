// Local HTTP-controlled Mineflayer companion bot v4.0 (zero extra items, pure JS, MC 26.2 via ViaProxy).

import http from 'node:http';
import mineflayer from 'mineflayer';
import pkgPathfinder from 'mineflayer-pathfinder';
import { plugin as pvp } from 'mineflayer-pvp';
import { plugin as collectBlock } from 'mineflayer-collectblock';
import { loader as autoEat } from 'mineflayer-auto-eat';

import { BotStateStore, VALID_COMPANION_MODES } from './state.js';
import { BodyController } from './body.js';
import { CompanionSkills } from './skills.js';
import { BlueprintBuilder } from './builder.js';
import { SurvivalReflex, hardenMovements, BANNED_FOODS } from './reflex.js';
import { CombatEngine } from './combat.js';
import { equipBestArmor } from './equip.js';
import { buildPovSnapshot } from './pov.js';

const { pathfinder, Movements } = pkgPathfinder;

const TOXIC_BANNED_FOOD = Array.from(BANNED_FOODS);

const args = process.argv.slice(2);
const argVal = (flag, fallback) => {
  const idx = args.indexOf(flag);
  return idx >= 0 && args[idx + 1] ? args[idx + 1] : fallback;
};

const DRY_RUN = args.includes('--dry-run');
const API_PORT = Number(
  process.env.BOT_API_PORT
    || argVal('--api-port', DRY_RUN && args.includes('--port') ? argVal('--port', '8781') : '8781'),
);
const MC_HOST = process.env.BOT_HOST || argVal('--host', '127.0.0.1');
const MC_PORT = Number(process.env.BOT_PORT || argVal('--port', '25566'));
const MC_USER = process.env.BOT_USERNAME || argVal('--username', 'Xiaoyi');
const MC_VERSION = process.env.BOT_MC_VERSION || argVal('--version', '26.1');
const OWNER_NAME = process.env.BOT_OWNER || argVal('--owner', '');

const store = new BotStateStore({
  owner: OWNER_NAME,
  guardEnabled: process.env.BOT_GUARD !== '0',
  autoTorch: process.env.BOT_AUTO_TORCH !== '0',
  autoSleep: process.env.BOT_AUTO_SLEEP !== '0',
  autoEat: process.env.BOT_AUTO_EAT !== '0',
  survivalReflexes: process.env.BOT_SURVIVAL_REFLEXES !== '0',
  companionMode: process.env.BOT_COMPANION_MODE || 'follow',
  skinVariant: process.env.BOT_SKIN_VARIANT || 'mint_3d',
  cpmEmotesEnabled: process.env.BOT_CPM_EMOTES !== '0',
  autoCorpseRun: process.env.BOT_AUTO_CORPSE_RUN === '1',
});

let lastCorpseRunAt = 0;

let bot = null;
const body = new BodyController(() => bot, store);
const builder = new BlueprintBuilder(() => bot, store);
const combat = new CombatEngine(() => bot, store);
const skills = new CompanionSkills(() => bot, store, body, () => builder, () => combat);
const reflex = new SurvivalReflex(() => bot, store, () => builder, () => skills);

const timers = [];

function translateConnError(msg) {
  const s = String(msg || '');
  if (s.includes('ECONNREFUSED')) return '连不上端口：请先在 MC 里点击「对局域网开放」并确认端口正确';
  if (s.includes('ECONNRESET')) return '连接被断开：可能 MC 世界已关闭或 ViaProxy 协议不匹配';
  if (s.includes('ETIMEDOUT')) return '连接超时：请检查服务器地址/防火墙设置';
  return s.slice(0, 180);
}

function applyAutoEatConfig(instance) {
  if (!instance || !instance.autoEat) return;
  try {
    instance.autoEat.setOpts({
      priority: 'foodPoints',
      minHunger: 14,
      minHealth: 14,
      bannedFood: [...TOXIC_BANNED_FOOD],
      returnToLastItem: true,
    });
    if (store.config.autoEat) {
      instance.autoEat.enableAuto();
    } else {
      instance.autoEat.disableAuto();
    }
  } catch {}
}

function stopAllTimers() {
  for (const t of timers) {
    try { clearInterval(t); } catch {}
  }
  timers.length = 0;
}

function connectBot() {
  if (DRY_RUN) {
    store.lastError = '';
    return;
  }
  store.lastError = '';
  console.log(`[BOT] Connecting ${MC_USER} -> ${MC_HOST}:${MC_PORT} (protocol ${MC_VERSION})`);
  const instance = mineflayer.createBot({
    host: MC_HOST,
    port: MC_PORT,
    username: MC_USER,
    version: MC_VERSION,
    auth: 'offline',
    hideErrors: false,
  });
  bot = instance;

  instance.loadPlugin(pathfinder);
  instance.loadPlugin(pvp);
  instance.loadPlugin(collectBlock);
  instance.loadPlugin(autoEat);

  instance.once('spawn', () => {
    store.connected = true;
    store.lastError = '';
    const safeMove = hardenMovements(instance, Movements);
    instance.pathfinder.setMovements(safeMove);
    if (instance.collectBlock) {
      instance.collectBlock.movements = safeMove;
    }

    applyAutoEatConfig(instance);
    equipBestArmor(instance).catch(() => {});
    store.emitEvent('spawned', `${MC_USER} 已进入游戏陪你玩啦！`);
    console.log(`[BOT] Spawned at ${instance.entity?.position?.toString()}`);
    setTimeout(() => body.triggerEmote('wave').catch(() => {}), 900);
  });

  instance.on('respawn', () => {
    const dim = String(instance.game?.dimension || 'minecraft:overworld');
    try {
      const safeMove = hardenMovements(instance, Movements);
      instance.pathfinder.setMovements(safeMove);
      if (instance.collectBlock) {
        instance.collectBlock.movements = safeMove;
      }
    } catch {}
    store.inDeepDark = false;
    store.emitEvent('dimension_change', `已切换维度至 ${dim.replace(/^minecraft:/, '')}`);
    if (skills.mode === 'follow') {
      setTimeout(() => {
        try { skills.followOwner(); } catch {}
      }, 1200);
    }
  });

  instance.on('playerCollect', (collector) => {
    if (collector === instance.entity && builder.getStatus().status !== 'building') {
      equipBestArmor(instance).catch(() => {});
    }
  });

  instance.on('health', () => {
    if (instance.health <= 7 && Date.now() - store.lastLowHpAt > 15000) {
      store.lastLowHpAt = Date.now();
      store.setMood('worried', Math.max(15, store.mood.energy - 15));
      store.emitEvent('low_hp', `我血量只有 ${Math.round(instance.health)} 点啦！`);
    }
  });

  instance.on('entityHurt', (ent) => {
    try { combat.recordEntityHurt(ent, instance); } catch {}
  });

  instance.on('death', () => {
    const pos = instance.entity?.position;
    const dim = String(instance.game?.dimension || 'minecraft:overworld');
    if (pos) {
      const wp = {
        name: 'last_death',
        x: Math.round(pos.x * 10) / 10,
        y: Math.round(pos.y * 10) / 10,
        z: Math.round(pos.z * 10) / 10,
        dimension: dim,
        tag: '阵亡点',
      };
      store.lastDeathPos = { x: wp.x, y: wp.y, z: wp.z, dimension: dim, at: Date.now() };
      store.setWaypoint('last_death', wp);
      store.emitEvent('bot_death', '呜呜我挂掉重生了！已记下阵亡坐标。', { waypoint: wp });
      if (store.config.autoCorpseRun && Date.now() - lastCorpseRunAt > 90000) {
        lastCorpseRunAt = Date.now();
        setTimeout(() => {
          if (store.connected) {
            skills.execute({ action: 'recover_items' }).catch(() => {});
          }
        }, 2800);
      }
    } else {
      store.emitEvent('bot_death', '呜呜我挂掉重生了！');
    }
    builder.handleDisconnect();
    skills.stopAll(true);
    store.finishTask('error', '意外阵亡');
  });

  instance.on('kicked', (reason) => {
    store.connected = false;
    builder.handleDisconnect();
    skills.stopAll(true);
    store.lastError = `被踢出: ${typeof reason === 'string' ? reason : JSON.stringify(reason)}`.slice(0, 180);
    store.emitEvent('disconnected', store.lastError);
    console.log('[BOT] Kicked:', store.lastError);
  });

  instance.on('messagestr', (msg) => {
    const s = String(msg || '');
    if (
      s.includes('You do not have permission') ||
      s.includes('Unknown or incomplete command') ||
      s.includes('未知或不完整的命令') ||
      s.includes('没有权限')
    ) {
      if (s.includes('setblock') || s.includes('tp') || s.includes('clear') || s.includes('cpm') || s.includes('permission') || s.includes('权限')) {
        store.emitEvent('permission_warn', '局域网可能未开启「允许作弊」，精准建造或传送需要重开局域网并勾选允许作弊');
      }
    }
  });

  instance.on('error', (err) => {
    store.lastError = translateConnError(err?.message || err);
    console.log('[BOT] Error:', store.lastError);
  });

  instance.on('end', (reason) => {
    store.connected = false;
    builder.handleDisconnect();
    skills.stopAll(true);
    if (!store.lastError) store.lastError = `已断开: ${reason || 'end'}`;
    store.emitEvent('disconnected', store.lastError);
    console.log('[BOT] Disconnected:', reason);
  });
}

// 50ms ultra-light fall-watcher for 20Hz Water Bucket MLG rescue (0 work when grounded)
timers.push(setInterval(() => {
  if (store.connected && bot?.entity && !bot.entity.onGround && (bot.entity.velocity?.y ?? 0) <= -0.48) {
    try { reflex.tryWaterMlg(); } catch {}
  }
}, 50));

// 250ms zero-LLM survival reflex + all-mob tactical combat loop (reflex always preempts combat!)
timers.push(setInterval(() => {
  if (store.connected) {
    let preempted = false;
    try { preempted = Boolean(reflex.tick()); } catch {}
    if (!preempted && builder.getStatus().status !== 'building') {
      const cMode = store.config.companionMode || 'follow';
      const busy = ['mining', 'chopping', 'fishing', 'farming', 'tunneling', 'crafting'].includes(skills.mode);
      if (cMode !== 'builder' && !busy && !store.inDeepDark && (bot?.health ?? 20) > 8) {
        try {
          const ownerInfo = store.findOwnerEntity(bot);
          const anchor = ownerInfo ? ownerInfo.entity.position : bot?.entity?.position;
          combat.tick({ scanRange: cMode === 'guard' ? 16 : 11, anchorPos: anchor });
        } catch {}
      }
    }
  }
}, 250));

// 1500ms ambient & guard loop
timers.push(setInterval(() => {
  if (store.connected) {
    try { body.tickIdleLook(); } catch {}
    try { skills.tickGuardAndAmbient(); } catch {}
  }
}, 1500));

// 5000ms auto-armor check (skipped while building)
timers.push(setInterval(() => {
  if (store.connected && bot && builder.getStatus().status !== 'building') {
    equipBestArmor(bot).catch(() => {});
  }
}, 5000));

function readJsonBody(req, maxBytes = 16 * 1024 * 1024) {
  return new Promise((resolve) => {
    const chunks = [];
    let total = 0;
    let settled = false;
    const finish = (result) => {
      if (!settled) {
        settled = true;
        resolve(result);
      }
    };
    req.on('error', (err) => finish({ ok: false, status: 400, error: `读取请求失败: ${err?.message || err}` }));
    req.on('data', (chunk) => {
      total += chunk.length;
      if (total > maxBytes) {
        req.destroy();
        finish({ ok: false, status: 413, error: '请求体过大（超过 16MB）' });
        return;
      }
      chunks.push(chunk);
    });
    req.on('end', () => {
      try {
        const raw = Buffer.concat(chunks).toString('utf8');
        if (!raw) {
          finish({ ok: true, data: {} });
          return;
        }
        const parsed = JSON.parse(raw);
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
          finish({ ok: false, status: 400, error: '请求 JSON 必须为对象' });
          return;
        }
        finish({ ok: true, data: parsed });
      } catch {
        finish({ ok: false, status: 400, error: '非法 JSON 格式' });
      }
    });
  });
}

function sendJson(res, status, obj) {
  if (res.headersSent) return;
  const bodyStr = JSON.stringify(obj);
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Cache-Control': 'no-store',
  });
  res.end(bodyStr);
}

const server = http.createServer(async (req, res) => {
  let urlObj;
  try {
    urlObj = new URL(req.url || '/', `http://127.0.0.1:${API_PORT}`);
  } catch {
    return sendJson(res, 400, { ok: false, error: 'invalid url' });
  }
  const p = urlObj.pathname;

  try {
    if (req.method === 'GET' && p === '/health') {
      return sendJson(res, 200, { ok: true, connected: store.connected, dryRun: DRY_RUN, username: MC_USER });
    }
    if (req.method === 'GET' && p === '/state') {
      const snap = store.snapshot(bot);
      snap.buildStatus = builder.getStatus();
      return sendJson(res, 200, snap);
    }
    if (req.method === 'GET' && p === '/pov') {
      if (!store.connected || !bot || !bot.entity) {
        return sendJson(res, 200, { ok: false, connected: false });
      }
      return sendJson(res, 200, buildPovSnapshot(bot, store));
    }
    if (req.method === 'GET' && p === '/build/status') {
      return sendJson(res, 200, builder.getStatus());
    }
    if (req.method === 'POST' && p === '/build/start') {
      const bodyRes = await readJsonBody(req);
      if (!bodyRes.ok) return sendJson(res, bodyRes.status, { ok: false, error: bodyRes.error });
      const out = builder.start(bodyRes.data);
      return sendJson(res, out.ok ? 200 : 400, out);
    }
    if (req.method === 'POST' && p === '/build/pause') {
      const out = builder.pause();
      return sendJson(res, out.ok ? 200 : 400, out);
    }
    if (req.method === 'POST' && p === '/build/resume') {
      const out = builder.resume();
      return sendJson(res, out.ok ? 200 : 400, out);
    }
    if (req.method === 'POST' && p === '/build/cancel') {
      const out = builder.cancel();
      return sendJson(res, out.ok ? 200 : 400, out);
    }
    if (req.method === 'GET' && p === '/events') {
      const sinceRaw = Number(urlObj.searchParams.get('since') || '0');
      const since = Number.isFinite(sinceRaw) ? sinceRaw : 0;
      return sendJson(res, 200, { events: store.getEventsSince(since) });
    }
    if (req.method === 'POST' && p === '/action') {
      const bodyRes = await readJsonBody(req);
      if (!bodyRes.ok) return sendJson(res, bodyRes.status, { ok: false, error: bodyRes.error });
      const out = await skills.execute(bodyRes.data);
      return sendJson(res, out.ok ? 200 : 400, out);
    }
    if (req.method === 'POST' && p === '/config') {
      const bodyRes = await readJsonBody(req);
      if (!bodyRes.ok) return sendJson(res, bodyRes.status, { ok: false, error: bodyRes.error });
      const data = bodyRes.data;
      if ('owner' in data && typeof data.owner === 'string') store.config.owner = data.owner.trim();
      for (const k of ['guardEnabled', 'autoTorch', 'autoSleep', 'autoEat', 'cpmEmotesEnabled', 'survivalReflexes', 'autonomousLife', 'autoCorpseRun']) {
        if (k in data) store.config[k] = Boolean(data[k]);
      }
      if ('skinVariant' in data && typeof data.skinVariant === 'string') {
        store.config.skinVariant = data.skinVariant.trim() || store.config.skinVariant;
      }
      if ('companionMode' in data || 'companion_mode' in data) {
        const cm = String(data.companionMode ?? data.companion_mode ?? '').toLowerCase();
        if (VALID_COMPANION_MODES.has(cm)) {
          store.config.companionMode = cm;
        }
      }
      if (bot) applyAutoEatConfig(bot);
      return sendJson(res, 200, { ok: true, config: store.config });
    }
    if (req.method === 'POST' && p === '/disconnect') {
      stopAllTimers();
      try {
        if (bot) bot.quit('bye');
      } catch {}
      store.connected = false;
      sendJson(res, 200, { ok: true });
      setTimeout(() => process.exit(0), 250);
      return;
    }

    sendJson(res, 404, { ok: false, error: 'not found' });
  } catch (err) {
    sendJson(res, 500, { ok: false, error: String(err?.message || err).slice(0, 200) });
  }
});

process.on('unhandledRejection', (reason) => {
  console.log('[BOT] unhandledRejection:', String(reason?.message || reason).slice(0, 200));
});
process.on('uncaughtException', (err) => {
  console.log('[BOT] uncaughtException:', String(err?.message || err).slice(0, 200));
});

server.listen(API_PORT, '127.0.0.1', () => {
  console.log(`[BOT_API] Listening on http://127.0.0.1:${API_PORT}`);
  connectBot();
});

function shutdown() {
  stopAllTimers();
  try { builder.handleDisconnect(); } catch {}
  try { if (bot) bot.quit('shutdown'); } catch {}
  try { server.close(); } catch {}
  process.exit(0);
}

process.on('SIGTERM', shutdown);
process.on('SIGINT', shutdown);
