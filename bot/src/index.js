// Local HTTP-controlled Mineflayer companion bot (zero extra items, MC 26.2 via ViaProxy).

import http from 'node:http';
import mineflayer from 'mineflayer';
import pkgPathfinder from 'mineflayer-pathfinder';
import { plugin as pvp } from 'mineflayer-pvp';
import { plugin as collectBlock } from 'mineflayer-collectblock';
import { loader as autoEat } from 'mineflayer-auto-eat';

import { BotStateStore } from './state.js';
import { BodyController } from './body.js';
import { CompanionSkills } from './skills.js';
import { BlueprintBuilder } from './builder.js';

const { pathfinder, Movements } = pkgPathfinder;

const args = process.argv.slice(2);
const argVal = (flag, fallback) => {
  const idx = args.indexOf(flag);
  return idx >= 0 && args[idx + 1] ? args[idx + 1] : fallback;
};

const API_PORT = Number(process.env.BOT_API_PORT || argVal('--api-port', '8781'));
const MC_HOST = process.env.BOT_HOST || argVal('--host', '127.0.0.1');
const MC_PORT = Number(process.env.BOT_PORT || argVal('--port', '25566'));
const MC_USER = process.env.BOT_USERNAME || argVal('--username', 'Xiaoyi');
const MC_VERSION = process.env.BOT_MC_VERSION || argVal('--version', '26.1');
const OWNER_NAME = process.env.BOT_OWNER || argVal('--owner', '');
const DRY_RUN = args.includes('--dry-run');

const store = new BotStateStore({
  owner: OWNER_NAME,
  guardEnabled: process.env.BOT_GUARD !== '0',
  autoTorch: process.env.BOT_AUTO_TORCH !== '0',
  autoSleep: process.env.BOT_AUTO_SLEEP !== '0',
  autoEat: process.env.BOT_AUTO_EAT !== '0',
  skinVariant: process.env.BOT_SKIN_VARIANT || 'mint_3d',
  cpmEmotesEnabled: process.env.BOT_CPM_EMOTES !== '0',
});

let bot = null;
const body = new BodyController(() => bot, store);
const skills = new CompanionSkills(() => bot, store, body);
const builder = new BlueprintBuilder(() => bot, store);

function translateConnError(msg) {
  const s = String(msg || '');
  if (s.includes('ECONNREFUSED')) return '连不上端口：请先在 MC 里点击「对局域网开放」并确认端口正确';
  if (s.includes('ECONNRESET')) return '连接被断开：可能 MC 世界已关闭或 ViaProxy 协议不匹配';
  if (s.includes('ETIMEDOUT')) return '连接超时：请检查服务器地址/防火墙设置';
  return s.slice(0, 180);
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
    const defaultMove = new Movements(instance);
    defaultMove.canDig = true;
    defaultMove.allow1by1towers = false;
    instance.pathfinder.setMovements(defaultMove);
    if (instance.collectBlock) {
      instance.collectBlock.movements = defaultMove;
    }

    if (instance.autoEat && store.config.autoEat) {
      try {
        instance.autoEat.setOpts({ priority: 'foodPoints', startAt: 14, bannedFood: [] });
        instance.autoEat.enableAuto();
      } catch {}
    }
    store.emitEvent('spawned', `${MC_USER} 已进入游戏陪你玩啦！`);
    console.log(`[BOT] Spawned at ${instance.entity?.position?.toString()}`);
    // Wave gently on arrival
    setTimeout(() => body.triggerEmote('wave').catch(() => {}), 900);
  });

  instance.on('health', () => {
    if (instance.health <= 7 && Date.now() - store.lastLowHpAt > 15000) {
      store.lastLowHpAt = Date.now();
      store.emitEvent('low_hp', `我血量只有 ${Math.round(instance.health)} 点啦！`);
    }
  });

  instance.on('death', () => {
    store.emitEvent('bot_death', '呜呜我挂掉重生了！');
    store.finishTask('error', '意外阵亡');
  });

  instance.on('kicked', (reason) => {
    store.connected = false;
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
    if (!store.lastError) store.lastError = `已断开: ${reason || 'end'}`;
    store.emitEvent('disconnected', store.lastError);
    console.log('[BOT] Disconnected:', reason);
  });
}

setInterval(() => {
  if (store.connected) {
    body.tickIdleLook();
    skills.tickGuardAndAmbient();
  }
}, 1500);

function readJsonBody(req, maxBytes = 16 * 1024 * 1024) {
  return new Promise((resolve) => {
    const chunks = [];
    let total = 0;
    req.on('data', (chunk) => {
      total += chunk.length;
      if (total > maxBytes) {
        req.destroy();
        resolve({});
        return;
      }
      chunks.push(chunk);
    });
    req.on('end', () => {
      try {
        const raw = Buffer.concat(chunks).toString('utf8');
        resolve(raw ? JSON.parse(raw) : {});
      } catch {
        resolve({});
      }
    });
  });
}

function sendJson(res, status, obj) {
  const bodyStr = JSON.stringify(obj);
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Cache-Control': 'no-store',
  });
  res.end(bodyStr);
}

const server = http.createServer(async (req, res) => {
  const urlObj = new URL(req.url || '/', `http://127.0.0.1:${API_PORT}`);
  const p = urlObj.pathname;

  if (req.method === 'GET' && p === '/health') {
    return sendJson(res, 200, { ok: true, connected: store.connected, dryRun: DRY_RUN, username: MC_USER });
  }
  if (req.method === 'GET' && p === '/state') {
    const snap = store.snapshot(bot);
    snap.buildStatus = builder.getStatus();
    return sendJson(res, 200, snap);
  }
  if (req.method === 'GET' && p === '/build/status') {
    return sendJson(res, 200, builder.getStatus());
  }
  if (req.method === 'POST' && p === '/build/start') {
    const data = await readJsonBody(req);
    const out = builder.start(data);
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
    const since = Number(urlObj.searchParams.get('since') || '0');
    return sendJson(res, 200, { events: store.getEventsSince(since) });
  }
  if (req.method === 'POST' && p === '/action') {
    const data = await readJsonBody(req);
    const out = await skills.execute(data);
    return sendJson(res, out.ok ? 200 : 400, out);
  }
  if (req.method === 'POST' && p === '/config') {
    const data = await readJsonBody(req);
    for (const k of ['owner', 'guardEnabled', 'autoTorch', 'autoSleep', 'autoEat', 'skinVariant', 'cpmEmotesEnabled']) {
      if (k in data) store.config[k] = data[k];
    }
    return sendJson(res, 200, { ok: true, config: store.config });
  }
  if (req.method === 'POST' && p === '/disconnect') {
    try {
      if (bot) bot.quit('bye');
    } catch {}
    store.connected = false;
    sendJson(res, 200, { ok: true });
    setTimeout(() => process.exit(0), 250);
    return;
  }

  sendJson(res, 404, { ok: false, error: 'not found' });
});

server.listen(API_PORT, '127.0.0.1', () => {
  console.log(`[BOT_API] Listening on http://127.0.0.1:${API_PORT}`);
  connectBot();
});

process.on('SIGTERM', () => {
  try { if (bot) bot.quit('shutdown'); } catch {}
  process.exit(0);
});
process.on('SIGINT', () => {
  try { if (bot) bot.quit('shutdown'); } catch {}
  process.exit(0);
});
