/* Zero-CDN Control Panel client + CSS3D Minecraft Slim Character Renderer */

let stateCache = null;
let itemsZh = {};
let stageStudioMode = false;
let currentSkinUrl = '';
let formHydrated = false;
let fbResults = {};

const rigState = {
  rx: -9,
  ry: -24,
  dragging: false,
  lastX: 0,
  lastY: 0,
  autoSpin: true,
};

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function toast(msg, isErr = false) {
  const host = document.getElementById('toast-host');
  const el = document.createElement('div');
  el.className = 'toast' + (isErr ? ' err' : '');
  el.textContent = msg;
  host.appendChild(el);
  setTimeout(() => el.remove(), 3200);
}

async function api(url, opts = {}) {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json' },
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok && data.error) throw new Error(data.error);
  return data;
}

// ==================== CSS3D Minecraft Slim Character Stage ====================

function sliceUV(img, sx, sy, sw, sh) {
  const c = document.createElement('canvas');
  c.width = sw;
  c.height = sh;
  const ctx = c.getContext('2d');
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(img, sx, sy, sw, sh, 0, 0, sw, sh);
  return c.toDataURL('image/png');
}

function makeCube(img, w, h, d, tx, ty, cx, cy, cz, scale = 1, isOverlay = false) {
  const px = 5.35;
  const W = w * px * scale;
  const H = h * px * scale;
  const D = d * px * scale;
  const box = document.createElement('div');
  box.className = 'mc-box';
  box.style.transform = `translate3d(${cx * px - W / 2}px, ${cy * px - H / 2}px, ${cz * px}px)`;

  const faces = [
    { cls: 'front', fw: W, fh: H, uv: [tx + d, ty + d, w, h], tf: `translateZ(${D / 2}px)` },
    { cls: 'back', fw: W, fh: H, uv: [tx + d + w + d, ty + d, w, h], tf: `rotateY(180deg) translateZ(${D / 2}px)` },
    { cls: 'right', fw: D, fh: H, uv: [tx, ty + d, d, h], tf: `rotateY(-90deg) translateZ(${W / 2}px)` },
    { cls: 'left', fw: D, fh: H, uv: [tx + d + w, ty + d, d, h], tf: `rotateY(90deg) translateZ(${W / 2}px)` },
    { cls: 'top', fw: W, fh: D, uv: [tx + d, ty, w, d], tf: `rotateX(90deg) translateZ(${H / 2}px)` },
    { cls: 'bottom', fw: W, fh: D, uv: [tx + d + w, ty, w, d], tf: `rotateX(-90deg) translateZ(${H / 2}px)` },
  ];

  for (const f of faces) {
    const el = document.createElement('div');
    el.className = 'mc-face' + (isOverlay ? ' overlay' : '');
    el.style.width = `${f.fw}px`;
    el.style.height = `${f.fh}px`;
    el.style.left = `${(W - f.fw) / 2}px`;
    el.style.top = `${(H - f.fh) / 2}px`;
    el.style.transform = f.tf;
    el.style.backgroundImage = `url(${sliceUV(img, f.uv[0], f.uv[1], f.uv[2], f.uv[3])})`;
    box.appendChild(el);
  }
  return box;
}

function render3DSkin(variant) {
  const skinUrl = variant === 'starry_3d' ? '/api/assets/xiaoyi_starry_slim.png' : '/api/assets/xiaoyi_slim.png';
  const prevUrl = variant === 'starry_3d' ? '/api/assets/xiaoyi_starry_preview.png' : '/api/assets/xiaoyi_preview.png';
  document.getElementById('studio-img').src = prevUrl;
  if (currentSkinUrl === skinUrl) return;
  currentSkinUrl = skinUrl;

  const img = new Image();
  img.crossOrigin = 'anonymous';
  img.onload = () => {
    const rig = document.getElementById('mc-rig');
    rig.innerHTML = '';
    // Head + Hair/Headset overlay
    rig.appendChild(makeCube(img, 8, 8, 8, 0, 0, 0, -10.5, 0, 1.0, false));
    rig.appendChild(makeCube(img, 8, 8, 8, 32, 0, 0, -10.5, 0, 1.08, true));
    // Torso + Jacket overlay
    rig.appendChild(makeCube(img, 8, 12, 4, 16, 16, 0, -0.5, 0, 1.0, false));
    rig.appendChild(makeCube(img, 8, 12, 4, 16, 32, 0, -0.5, 0, 1.05, true));
    // Slim Right Arm (3x12x4) & Left Arm
    rig.appendChild(makeCube(img, 3, 12, 4, 40, 16, -5.5, -0.5, 0, 1.0, false));
    rig.appendChild(makeCube(img, 3, 12, 4, 32, 48, 5.5, -0.5, 0, 1.0, false));
    // Legs (4x12x4)
    rig.appendChild(makeCube(img, 4, 12, 4, 0, 16, -2, 11.5, 0, 1.0, false));
    rig.appendChild(makeCube(img, 4, 12, 4, 16, 48, 2, 11.5, 0, 1.0, false));
  };
  img.src = skinUrl;
}

function initStageDrag() {
  const vp = document.getElementById('stage-viewport');
  const rig = document.getElementById('mc-rig');
  vp.addEventListener('pointerdown', (e) => {
    if (stageStudioMode) return;
    rigState.dragging = true;
    rigState.autoSpin = false;
    rigState.lastX = e.clientX;
    rigState.lastY = e.clientY;
    vp.setPointerCapture(e.pointerId);
  });
  vp.addEventListener('pointermove', (e) => {
    if (!rigState.dragging) return;
    rigState.ry += (e.clientX - rigState.lastX) * 0.7;
    rigState.rx = Math.max(-45, Math.min(35, rigState.rx - (e.clientY - rigState.lastY) * 0.45));
    rigState.lastX = e.clientX;
    rigState.lastY = e.clientY;
    rig.style.transform = `rotateX(${rigState.rx}deg) rotateY(${rigState.ry}deg)`;
  });
  vp.addEventListener('pointerup', () => { rigState.dragging = false; });

  let t = 0;
  setInterval(() => {
    if (stageStudioMode || rigState.dragging) return;
    t += 0.04;
    if (rigState.autoSpin) rigState.ry += 0.35;
    const bob = Math.sin(t) * 2.2;
    rig.style.transform = `translateY(${bob}px) rotateX(${rigState.rx}deg) rotateY(${rigState.ry}deg)`;
  }, 33);
}

function toggleStageMode() {
  stageStudioMode = !stageStudioMode;
  document.getElementById('mc-stage').classList.toggle('hidden', stageStudioMode);
  document.getElementById('studio-img').classList.toggle('hidden', !stageStudioMode);
  document.getElementById('stage-hint').classList.toggle('hidden', stageStudioMode);
  document.getElementById('btn-stage-mode').textContent = stageStudioMode ? '切回 360° 交互' : '影棚四视图';
}

// ==================== Navigation ====================

function switchTab(name) {
  document.querySelectorAll('.tab-btn').forEach((b) => b.classList.toggle('active', b.dataset.tab === name));
  document.querySelectorAll('.tab-pane').forEach((p) => p.classList.toggle('active', p.id === `tab-${name}`));
  if (name === 'logs') loadLogs();
}

// ==================== Rendering ====================

function zhItemName(rawName, fallback) {
  const key = String(rawName || '').replace('minecraft:', '').toLowerCase();
  return itemsZh[key] || fallback || rawName || '';
}

function renderFallbackList(cfg) {
  const container = document.getElementById('fallback-list');
  const providers = cfg.fallback_providers || {};
  const order = cfg.fallback_order || Object.keys(providers);
  container.innerHTML = order.map((k) => {
    const p = providers[k] || {};
    const res = fbResults[k];
    let latHtml = p.has_key ? '<span class="fb-latency">已配置密钥</span>' : '<span class="fb-latency" style="color:var(--muted)">未填密钥</span>';
    if (res) {
      latHtml = res.ok
        ? `<span class="fb-latency">${res.latency_ms}ms · 可用</span>`
        : `<span class="fb-latency err">${esc(res.error || '失败')}</span>`;
    }
    return `
      <div class="fb-row" data-fb="${esc(k)}">
        <div>
          <label class="fb-title"><input type="checkbox" class="fb-en" ${p.enabled ? 'checked' : ''} />${esc(p.label || k)}</label>
          ${latHtml}
        </div>
        <input type="text" class="fb-url" value="${esc(p.base_url || '')}" placeholder="Base URL" />
        <input type="text" class="fb-model" value="${esc(p.model || '')}" placeholder="模型名" />
        <input type="password" class="fb-key" value="" placeholder="${p.has_key ? '已保存 (' + esc(p.api_key_masked) + ')' : 'API Key（留空不变）'}" />
        <button class="btn sm" type="button" onclick="testFallback('${esc(k)}')">一键测速</button>
      </div>
    `;
  }).join('');
}

function hydrateForms(cfg) {
  document.getElementById('cfg-model').value = cfg.model || 'gemini-helium';
  document.getElementById('cfg-effort').value = cfg.effort || 'medium';
  document.getElementById('cfg-interval').value = String(cfg.proactive_interval_sec || 20);
  document.getElementById('cfg-persona').value = cfg.persona || 'lively';
  document.getElementById('cfg-voice').value = cfg.voice || 'zh-CN-XiaoyiNeural';
  document.getElementById('cfg-proactive').checked = Boolean(cfg.proactive_enabled);
  document.getElementById('cfg-local-chatter').checked = Boolean(cfg.local_event_chatter);
  document.getElementById('cfg-fb-enabled').checked = Boolean(cfg.fallback_enabled);

  document.getElementById('cfg-bot-host').value = cfg.bot_host || '127.0.0.1';
  document.getElementById('cfg-bot-port').value = cfg.bot_port || 25565;
  document.getElementById('cfg-bot-user').value = cfg.bot_username || 'Xiaoyi';
  document.getElementById('cfg-bot-owner').value = cfg.bot_owner || '';
  document.getElementById('cfg-bot-bridge').value = cfg.bot_bridge_mode || 'viaproxy';
  document.getElementById('cfg-bot-bridge-port').value = cfg.bot_bridge_port || 25566;

  document.getElementById('cfg-bot-guard').checked = Boolean(cfg.bot_guard_enabled);
  document.getElementById('cfg-bot-torch').checked = Boolean(cfg.bot_auto_torch);
  document.getElementById('cfg-bot-sleep').checked = Boolean(cfg.bot_auto_sleep);
  document.getElementById('cfg-bot-eat').checked = Boolean(cfg.bot_auto_eat);
  document.getElementById('cfg-bot-chat').checked = Boolean(cfg.bot_chat_reply);
  document.getElementById('cfg-cpm-emotes').checked = Boolean(cfg.cpm_emotes_enabled);
  document.getElementById('cfg-hud-enabled').checked = Boolean(cfg.hud_enabled);
  document.getElementById('cfg-open-panel').checked = Boolean(cfg.open_panel_on_start);
  document.getElementById('cfg-start-muted').checked = Boolean(cfg.start_muted);
  renderFallbackList(cfg);
}

function renderState(s) {
  stateCache = s;
  const cfg = s.config || {};
  const bot = s.bot || {};
  const env = s.env || {};
  const connected = Boolean(bot.connected);

  if (!formHydrated) {
    hydrateForms(cfg);
    formHydrated = true;
  }

  // Top live pills
  const dot = document.getElementById('top-live-dot');
  dot.className = 'live-dot ' + (s.phase === 'thinking' ? 'thinking' : s.phase === 'speaking' ? 'speaking' : (s.listening || connected) ? 'on' : '');

  const pBrain = document.getElementById('pill-brain');
  pBrain.textContent = `AGY · ${s.model_label || 'Helium'} ${s.effort_label || 'Med'}`;
  pBrain.className = 'pill info';

  const pMic = document.getElementById('pill-mic');
  pMic.textContent = s.listening ? '持续收音中' : '已静音';
  pMic.className = 'pill ' + (s.listening ? 'ok' : '');

  const visionLabel = { smart: connected ? '看屏已自动省流' : '智能看屏', always: '始终看屏', off: '已关看屏' }[cfg.vision_mode || 'smart'];
  const pVis = document.getElementById('pill-vision');
  pVis.textContent = visionLabel;
  pVis.className = 'pill ' + (cfg.vision_mode === 'smart' && connected ? 'ok' : cfg.vision_mode === 'always' ? 'warn' : 'soft');

  const pBot = document.getElementById('pill-bot');
  pBot.textContent = connected ? `实体在线 · ${bot.username}` : (bot.starting ? '连接中…' : '未进游戏');
  pBot.className = 'pill ' + (connected ? 'ok' : bot.starting ? 'warn' : '');

  const pCpm = document.getElementById('pill-cpm');
  pCpm.textContent = env.cpm_installed ? 'CPM 26.2 就绪' : '未装 CPM';
  pCpm.className = 'pill ' + (env.cpm_installed ? 'ok' : 'warn');

  const connectBtn = document.getElementById('btn-bot-connect');
  connectBtn.textContent = connected || bot.running ? '断开实体伙伴' : '一键连接实体伙伴';
  connectBtn.classList.toggle('connected', connected || bot.running);
  document.getElementById('btn-mic').textContent = s.listening ? '静音暂停 (Alt+V)' : '开麦聊天 (Alt+V)';

  // Skin stage
  const sv = cfg.skin_variant || 'mint_3d';
  const skinLabelMap = { mint_3d: '3D 薄荷少女（CPM）', starry_3d: '3D 星空裙（CPM）', vanilla_2d: '原版 2D Slim 皮肤' };
  document.getElementById('stage-variant-label').textContent = skinLabelMap[sv] || sv;
  document.querySelectorAll('.seg-btn[data-skin]').forEach((b) => b.classList.toggle('active', b.dataset.skin === sv));
  render3DSkin(sv);

  document.getElementById('cpm-status-line').textContent = env.cpm_installed
    ? `已检测到 ${env.cpm_filename || 'CustomPlayerModels'} · 零额外物品`
    : '尚未检测到 CPM 26.2 模组，可在「联机桥接」标签一键安装';

  // Vitals
  const hp = connected ? Number(bot.hp ?? 20) : 0;
  const food = connected ? Number(bot.food ?? 20) : 0;
  document.getElementById('bar-hp').style.width = connected ? `${Math.min(100, (hp / 20) * 100)}%` : '0%';
  document.getElementById('val-hp').textContent = connected ? `${hp}/20` : '--';
  document.getElementById('bar-food').style.width = connected ? `${Math.min(100, (food / 20) * 100)}%` : '0%';
  document.getElementById('val-food').textContent = connected ? `${food}/20` : '--';
  document.getElementById('meta-pos').textContent = connected && bot.pos ? `${Math.round(bot.pos.x)}, ${Math.round(bot.pos.y)}, ${Math.round(bot.pos.z)}` : '未连接';
  document.getElementById('meta-dist').textContent = connected && bot.ownerDist != null ? `${bot.ownerDist} 格` : '--';
  document.getElementById('meta-time').textContent = connected ? (bot.isNight ? '夜晚' : '白天') + (bot.isRaining ? ' · 雨' : '') : (s.save_summary?.time_label || '--');
  document.getElementById('meta-model').textContent = `${s.model_label || 'Helium'} ${s.effort_label || 'Med'}`;

  document.getElementById('btn-guard').classList.toggle('active', connected ? Boolean(bot.guardEnabled) : Boolean(cfg.bot_guard_enabled));

  // Vision cards highlight
  document.querySelectorAll('.mode-card[data-vision]').forEach((b) => b.classList.toggle('active', b.dataset.vision === (cfg.vision_mode || 'smart')));

  // Tasks
  const taskSum = document.getElementById('task-summary');
  const taskSteps = document.getElementById('task-steps');
  if (connected && bot.activeTask) {
    taskSum.textContent = `正在执行：${bot.activeTask.detail || bot.activeTask.name}`;
    taskSteps.innerHTML = (bot.taskSteps || []).map((st) => `<span class="step-chip ${esc(st.status)}">${st.status === 'done' ? '✓ ' : st.status === 'active' ? '● ' : ''}${esc(st.text)}</span>`).join('');
  } else {
    taskSum.textContent = connected ? '实体在线空闲 · 语音或下方直接指挥我' : '实体未连接 · 当前以桌面陪玩模式运行';
    const rec = (bot.recentTasks || []).slice(0, 4);
    taskSteps.innerHTML = rec.length
      ? rec.map((r) => `<span class="step-chip done">最近：${esc(r.text)}</span>`).join('')
      : '<div class="empty-tip">暂无进行中的任务。打开 MC「对局域网开放」后点击右上角一键连接，我就进游戏陪你开荒啦！</div>';
  }
  document.getElementById('vision-hint-pill').textContent = connected && cfg.vision_mode === 'smart'
    ? '已省流：自动停用截屏'
    : `看屏策略：${{ smart: '智能省流', always: '始终看屏', off: '关闭看屏' }[cfg.vision_mode || 'smart']}`;

  // Backpack vs Save overview
  const saveEl = document.getElementById('save-overview');
  const bpEl = document.getElementById('backpack-section');
  if (connected) {
    saveEl.classList.add('hidden');
    bpEl.classList.remove('hidden');
    const inv = bot.inventory || [];
    const filledCnt = inv.filter(Boolean).length;
    document.getElementById('inv-title').textContent = '随身 36 格背包与装备';
    document.getElementById('inv-subtitle').textContent = `来自实体伙伴 ${bot.username} 的实时状态（零额外物品）`;
    document.getElementById('inv-count').textContent = `已用 ${filledCnt}/36 格`;

    const eqSlots = [
      ['头盔', bot.armor?.[0]], ['胸甲', bot.armor?.[1]], ['护腿', bot.armor?.[2]],
      ['靴子', bot.armor?.[3]], ['副手', bot.offhand], ['主手', bot.heldItem],
    ];
    document.getElementById('equip-strip').innerHTML = eqSlots.map(([lbl, it]) => `
      <div class="slot ${it ? 'filled' : ''}">
        <span class="s-lbl">${lbl}</span>
        <span class="s-name">${it ? esc(zhItemName(it.name, it.displayName)) : '空'}</span>
      </div>
    `).join('');

    document.getElementById('inv-grid').innerHTML = inv.map((it) => `
      <div class="slot ${it ? 'filled' : ''}" title="${it ? esc(zhItemName(it.name, it.displayName) + ' ×' + it.count) : '空'}">
        <span class="s-name">${it ? esc(zhItemName(it.name, it.displayName)) : ''}</span>
        <span class="s-cnt">${it ? '×' + it.count : ''}</span>
      </div>
    `).join('');
  } else {
    bpEl.classList.add('hidden');
    saveEl.classList.remove('hidden');
    document.getElementById('inv-title').textContent = 'MC 26.2 存档只读速览';
    document.getElementById('inv-subtitle').textContent = '实体上线后自动切换为 36 格实时背包；离线期间随时读取本地存档';
    document.getElementById('inv-count').textContent = '只读安全模式';
    const svInfo = s.save_summary || {};
    saveEl.innerHTML = [
      ['当前存档', svInfo.world_name || '未检测到'],
      ['游戏天数', svInfo.day != null ? `第 ${svInfo.day} 天` : '--'],
      ['世界天气', svInfo.weather || '--'],
      ['玩家坐标', svInfo.coords || '--'],
    ].map(([k, v]) => `<div class="save-stat"><span>${esc(k)}</span><strong>${esc(v)}</strong></div>`).join('');
  }

  // Chat feed
  const feed = document.getElementById('chat-feed');
  const hist = s.chat_history || [];
  if (hist.length) {
    feed.innerHTML = hist.slice(-24).map((m) => `
      <div class="bubble ${esc(m.role)}">
        <div class="bubble-meta">
          <span>${esc(m.speaker || (m.role === 'user' ? '你' : '晓伊'))}</span>
          <span>${esc(m.meta || m.time || '')}</span>
        </div>
        <div>${esc(m.text)}</div>
      </div>
    `).join('');
    feed.scrollTop = feed.scrollHeight;
  }

  // LAN / ViaProxy / Telemetry
  const lanPill = document.getElementById('lan-detect-pill');
  if (s.detected_lan_port) {
    lanPill.textContent = `已自动发现局域网端口 ${s.detected_lan_port}`;
    lanPill.className = 'pill ok';
  } else {
    lanPill.textContent = '未检测到局域网开放（可手填端口）';
    lanPill.className = 'pill soft';
  }
  const vpReady = env.viaproxy?.ready;
  document.getElementById('vp-status-line').textContent =
    `Node.js: ${env.bot_deps_installed ? '就绪' : '缺依赖'} · ViaProxy 3.5.1: ${vpReady ? '就绪' : '需下载'} · Java: ${env.viaproxy?.java_path ? '已找到' : '缺失'}`;

  const usage = s.last_usage || {};
  const cacheTok = usage.cache_read_tokens || usage.cached_tokens || 0;
  const usageTxt = usage.duration_sec != null
    ? `上次 ${usage.engine || 'AGY'} · ${usage.duration_sec}s · 缓存命中 ${cacheTok} tok`
    : '等待首次对话遥测…';
  document.getElementById('usage-mini').textContent = usageTxt;
  document.getElementById('telemetry-line').textContent = usageTxt;
}

// ==================== Actions ====================

async function refreshState() {
  try {
    const s = await api('/api/state');
    renderState(s);
  } catch (e) {
    // quiet retry
  }
}

async function loadLogs() {
  try {
    const d = await api('/api/logs?limit=150');
    const box = document.getElementById('log-box');
    box.textContent = (d.lines || []).join('\n') || '暂无日志';
    box.scrollTop = box.scrollHeight;
  } catch {}
}

async function sendCmd(action, extra = {}) {
  try {
    const out = await api('/api/command', { method: 'POST', body: JSON.stringify({ action, ...extra }) });
    if (out.message) toast(out.message);
    await refreshState();
  } catch (e) {
    toast(e.message, true);
  }
}

async function sendChatInput() {
  const inp = document.getElementById('chat-input');
  const txt = inp.value.trim();
  if (!txt) return;
  inp.value = '';
  await sendCmd('send_chat', { text: txt });
}

async function toggleBotConnect() {
  const connectedOrRunning = Boolean(stateCache?.bot?.connected || stateCache?.bot?.running);
  try {
    if (connectedOrRunning) {
      await api('/api/bot/disconnect', { method: 'POST', body: '{}' });
      toast('已断开实体伙伴');
    } else {
      const out = await api('/api/bot/connect', { method: 'POST', body: '{}' });
      toast(out.message || '正在连接实体伙伴…');
    }
    await refreshState();
  } catch (e) {
    toast(e.message, true);
  }
}

async function botAction(payload) {
  try {
    const out = await api('/api/bot/action', { method: 'POST', body: JSON.stringify(payload) });
    if (out.message) toast(out.message);
    await refreshState();
  } catch (e) {
    toast(e.message, true);
  }
}

async function switchSkin(variant) {
  try {
    const out = await api('/api/skin/switch', { method: 'POST', body: JSON.stringify({ variant }) });
    toast(out.message || '已切换外观');
    await refreshState();
  } catch (e) {
    toast(e.message, true);
  }
}

async function setVisionMode(mode) {
  try {
    await api('/api/config', { method: 'POST', body: JSON.stringify({ vision_mode: mode }) });
    toast('已切换看屏策略');
    await refreshState();
  } catch (e) {
    toast(e.message, true);
  }
}

async function saveBrainConfig() {
  const payload = {
    model: document.getElementById('cfg-model').value,
    effort: document.getElementById('cfg-effort').value,
    proactive_interval_sec: Number(document.getElementById('cfg-interval').value),
    persona: document.getElementById('cfg-persona').value,
    voice: document.getElementById('cfg-voice').value,
    proactive_enabled: document.getElementById('cfg-proactive').checked,
    local_event_chatter: document.getElementById('cfg-local-chatter').checked,
  };
  try {
    await api('/api/config', { method: 'POST', body: JSON.stringify(payload) });
    toast('大脑与语音配置已保存');
    await refreshState();
  } catch (e) {
    toast(e.message, true);
  }
}

function collectFallbackPayload() {
  const providers = {};
  document.querySelectorAll('.fb-row').forEach((row) => {
    const k = row.dataset.fb;
    providers[k] = {
      enabled: row.querySelector('.fb-en').checked,
      base_url: row.querySelector('.fb-url').value.trim(),
      model: row.querySelector('.fb-model').value.trim(),
      api_key: row.querySelector('.fb-key').value.trim(),
    };
  });
  return {
    fallback_enabled: document.getElementById('cfg-fb-enabled').checked,
    fallback_providers: providers,
  };
}

async function saveFallbackConfig() {
  try {
    await api('/api/config', { method: 'POST', body: JSON.stringify(collectFallbackPayload()) });
    toast('备用 API 配置已保存');
    formHydrated = false;
    await refreshState();
  } catch (e) {
    toast(e.message, true);
  }
}

async function testFallback(key) {
  const row = document.querySelector(`.fb-row[data-fb="${key}"]`);
  const payload = {
    provider: key,
    base_url: row.querySelector('.fb-url').value.trim(),
    model: row.querySelector('.fb-model').value.trim(),
    api_key: row.querySelector('.fb-key').value.trim(),
  };
  try {
    toast(`正在测速 ${key}…`);
    const out = await api('/api/fallback/test', { method: 'POST', body: JSON.stringify(payload) });
    fbResults[key] = out;
    if (out.ok) toast(`${key} 测速成功：${out.latency_ms}ms`);
    else toast(`${key} 测速失败：${out.error}`, true);
    if (stateCache?.config) renderFallbackList(stateCache.config);
  } catch (e) {
    toast(e.message, true);
  }
}

async function saveBotConfig() {
  const payload = {
    bot_host: document.getElementById('cfg-bot-host').value.trim(),
    bot_port: Number(document.getElementById('cfg-bot-port').value || 25565),
    bot_username: document.getElementById('cfg-bot-user').value.trim() || 'Xiaoyi',
    bot_owner: document.getElementById('cfg-bot-owner').value.trim(),
    bot_bridge_mode: document.getElementById('cfg-bot-bridge').value,
    bot_bridge_port: Number(document.getElementById('cfg-bot-bridge-port').value || 25566),
    bot_guard_enabled: document.getElementById('cfg-bot-guard').checked,
    bot_auto_torch: document.getElementById('cfg-bot-torch').checked,
    bot_auto_sleep: document.getElementById('cfg-bot-sleep').checked,
    bot_auto_eat: document.getElementById('cfg-bot-eat').checked,
    bot_chat_reply: document.getElementById('cfg-bot-chat').checked,
    cpm_emotes_enabled: document.getElementById('cfg-cpm-emotes').checked,
    hud_enabled: document.getElementById('cfg-hud-enabled').checked,
    open_panel_on_start: document.getElementById('cfg-open-panel').checked,
    start_muted: document.getElementById('cfg-start-muted').checked,
  };
  try {
    await api('/api/config', { method: 'POST', body: JSON.stringify(payload) });
    toast('联机与功能开关已应用');
    await refreshState();
  } catch (e) {
    toast(e.message, true);
  }
}

async function setupComponent(kind) {
  try {
    toast(kind === 'cpm' ? '正在检查 / 安装 CPM 26.2…' : '正在检查 / 下载 ViaProxy 3.5.1…');
    const out = await api(`/api/setup/${kind}`, { method: 'POST', body: '{}' });
    toast(out.message || '安装完成');
    await refreshState();
  } catch (e) {
    toast(e.message, true);
  }
}

// ==================== Boot ====================

(async () => {
  initStageDrag();
  render3DSkin('mint_3d');
  const reqTab = new URLSearchParams(location.search).get('tab');
  if (reqTab) switchTab(reqTab);
  try {
    itemsZh = await api('/api/items_zh');
  } catch {}
  await refreshState();
  setInterval(refreshState, 1800);
})();
