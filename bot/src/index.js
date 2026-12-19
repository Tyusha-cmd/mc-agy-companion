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

  instance.on('error', (err) => {
    store.lastError = String(err?.message || err).slice(0, 180);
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

function readJsonBody(req) {
  return new Promise((resolve) => {
    let raw = '';
    req.on('data', (chunk) => {
      raw += chunk;
      if (raw.length > 65536) req.destroy();
    });
    req.on('end', () => {
      try {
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
    return sendJson(res, 200, store.snapshot(bot));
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
