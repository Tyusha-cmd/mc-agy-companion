/* =====================================================================
   星雾薄荷 · Atelier Companion HUD v4.0 Client
   100% Zero-CDN · Articulated CSS3D Slim Rig · Safe Event Delegation
   ===================================================================== */

let stateCache = null;
let itemsZh = {};
let stageStudioMode = false;
let currentSkinUrl = '';
let formHydrated = false;
let fbResults = {};
let currentInvTab = 'backpack';
let currentLogFilter = 'ALL';
let cachedLogLines = [];
let lastChatSig = '';
let lastTaskSig = '';
let lastWpSig = '';
let lastMemSig = '';
let lastChestSig = '';
let lastCraftSig = '';
let lastDiagSig = '';
let memCollapsed = false;
let schCatalogLoaded = false;
let currentBp = null;       // { source, id, rotation, summary, layer }
let currentMatDiff = {};    // { itemId: { id, zh, need, have_bot, have_chest, status } }
let layerMeta = null;       // { cell, ox, oz, bw, bd, cells }
let hoverCell = null;       // { gx, gz }
let animRafId = null;

const VALID_THEMES = new Set(['mint', 'sakura', 'nebula']);
const VALID_TABS = new Set(['overview', 'builder', 'brain', 'bot', 'logs']);

const MODE_LABELS = {
  follow: '陪玩跟随',
  base_keeper: '基地管家',
  miner: '矿洞搭子',
  builder: '建筑助手',
  guard: '护卫模式',
};

const POSE_LABELS = {
  idle: '呼吸待机',
  walk: '轻松散步',
  wave: '开心招手',
  cheer: '元气欢呼',
  mine: '挥镐挖矿',
};

const DIM_LABELS = {
  overworld: '主世界',
  'minecraft:overworld': '主世界',
  nether: '下界',
  the_nether: '下界',
  'minecraft:the_nether': '下界',
  end: '末地',
  the_end: '末地',
  'minecraft:the_end': '末地',
};

const rigState = {
  rx: -9,
  ry: -22,
  dragging: false,
  lastX: 0,
  lastY: 0,
  autoSpin: true,
  pose: 'idle',
  poseRevertTimer: null,
  parts: null, // { head, body, rArm, lArm, rLeg, lLeg }
  t: 0,
  lastTs: 0,
};

// ==================== Core Utilities ====================

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
}

function svgIcon(id, cls = 'ic sm') {
  return `<svg class="${cls}" aria-hidden="true"><use href="#${esc(id)}"/></svg>`;
}

function toast(msg, isErr = false) {
  const host = document.getElementById('toast-host');
  if (!host) return;
  const el = document.createElement('div');
  el.className = 'toast' + (isErr ? ' err' : '');
  el.textContent = msg;
  host.appendChild(el);
  setTimeout(() => el.remove(), 3400);
}

async function api(url, opts = {}) {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json' },
    ...opts,
  });
  let data = null;
  try {
    data = await res.json();
  } catch {
    data = {};
  }
  if (!res.ok) {
    throw new Error((data && (data.error || data.message)) || `请求失败 (HTTP ${res.status})`);
  }
  return data || {};
}

function zhItemName(rawName, fallback) {
  const key = String(rawName || '').replace(/^minecraft:/, '').toLowerCase();
  return itemsZh[key] || fallback || rawName || '';
}

function classifyItem(rawName) {
  const k = String(rawName || '').replace(/^minecraft:/, '').toLowerCase();
  if (/(pickaxe|axe|shovel|hoe|sword|bow|crossbow|trident|rod|shears|flint_and_steel|shield)/.test(k)) return 'tool';
  if (/(helmet|chestplate|leggings|boots|elytra|cap|tunic|pants)/.test(k)) return 'armor';
  if (/(ore|ingot|raw_|diamond|emerald|gold|iron|copper|coal|lapis|quartz|netherite|amethyst)/.test(k)) return 'ore';
  if (/(apple|bread|beef|pork|chicken|mutton|salmon|cod|fish|carrot|potato|pie|cookie|stew|melon|berry|kelp|golden_)/.test(k)) return 'food';
  if (/(redstone|repeater|comparator|observer|piston|hopper|dropper|dispenser|lever|button|torch|lamp|rail|sensor)/.test(k)) return 'redstone';
  if (/(log|plank|wood|stone|cobble|brick|glass|dirt|sand|gravel|slab|stair|wall|fence|door|wool|concrete|terracotta|leaves|sapling|bed|chest|lantern|furnace|table)/.test(k)) return 'block';
  return 'misc';
}

function getThemeColors() {
  const theme = document.documentElement.getAttribute('data-theme') || 'mint';
  if (theme === 'sakura') {
    return {
      canvasBg: '#f1ebf8',
      grid: 'rgba(100, 74, 138, 0.14)',
      border: 'rgba(219, 39, 119, 0.35)',
      ghost: 'rgba(139, 92, 246, 0.15)',
      cross: 'rgba(219, 39, 119, 0.48)',
      text: '#6d28d9',
    };
  }
  if (theme === 'nebula') {
    return {
      canvasBg: '#090616',
      grid: 'rgba(216, 180, 254, 0.10)',
      border: 'rgba(168, 85, 247, 0.42)',
      ghost: 'rgba(168, 85, 247, 0.16)',
      cross: 'rgba(34, 211, 238, 0.55)',
      text: '#a699c9',
    };
  }
  return {
    canvasBg: '#060b16',
    grid: 'rgba(148, 197, 255, 0.085)',
    border: 'rgba(52, 245, 197, 0.34)',
    ghost: 'rgba(92, 225, 255, 0.13)',
    cross: 'rgba(52, 245, 197, 0.52)',
    text: '#8ea3c0',
  };
}

// ==================== 3-Theme Instant Switcher ====================

function setTheme(theme, persist = true) {
  const t = VALID_THEMES.has(theme) ? theme : 'mint';
  document.documentElement.setAttribute('data-theme', t);
  if (persist) {
    try { localStorage.setItem('mc_agy_theme', t); } catch {}
  }
  document.querySelectorAll('.theme-btn[data-theme-set]').forEach((b) => {
    b.classList.toggle('active', b.dataset.themeSet === t);
  });
  if (currentBp?.layer) drawLayerCanvas(currentBp.layer);
  if (stateCache) drawRadar(stateCache.bot?.radar || stateCache.bot_state?.radar, Boolean(stateCache.bot?.inDeepDark), Boolean(stateCache.bot?.connected || stateCache.bot_state?.connected));
}

// ==================== Articulated CSS3D Minecraft Slim Rig ====================

function sliceUV(img, sx, sy, sw, sh) {
  const c = document.createElement('canvas');
  c.width = sw;
  c.height = sh;
  const ctx = c.getContext('2d');
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(img, sx, sy, sw, sh, 0, 0, sw, sh);
  return c.toDataURL('image/png');
}

function makeCube(img, w, h, d, tx, ty, cx, cy, cz, scale = 1, isOverlay = false, px = 4.65) {
  const W = w * px * scale;
  const H = h * px * scale;
  const D = d * px * scale;
  const box = document.createElement('div');
  box.className = 'mc-box';
  box.style.transform = `translate3d(${cx * px - W / 2}px, ${cy * px - H / 2}px, ${cz * px}px)`;

  const faces = [
    { fw: W, fh: H, uv: [tx + d, ty + d, w, h], tf: `translateZ(${D / 2}px)` },
    { fw: W, fh: H, uv: [tx + d + w + d, ty + d, w, h], tf: `rotateY(180deg) translateZ(${D / 2}px)` },
    { fw: D, fh: H, uv: [tx, ty + d, d, h], tf: `rotateY(-90deg) translateZ(${W / 2}px)` },
    { fw: D, fh: H, uv: [tx + d + w, ty + d, d, h], tf: `rotateY(90deg) translateZ(${W / 2}px)` },
    { fw: W, fh: D, uv: [tx + d, ty, w, d], tf: `rotateX(90deg) translateZ(${H / 2}px)` },
    { fw: W, fh: D, uv: [tx + d + w, ty, w, d], tf: `rotateX(-90deg) translateZ(${H / 2}px)` },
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

function makePart(px, pivotX, pivotY, pivotZ) {
  const part = document.createElement('div');
  part.className = 'mc-part';
  part.dataset.px = String(pivotX * px);
  part.dataset.py = String(pivotY * px);
  part.dataset.pz = String(pivotZ * px);
  part.style.transform = `translate3d(${pivotX * px}px, ${pivotY * px}px, ${pivotZ * px}px)`;
  return part;
}

function setPartRot(part, rx = 0, ry = 0, rz = 0, dy = 0) {
  if (!part) return;
  const px = Number(part.dataset.px || 0);
  const py = Number(part.dataset.py || 0) + dy;
  const pz = Number(part.dataset.pz || 0);
  part.style.transform = `translate3d(${px}px, ${py}px, ${pz}px) rotateX(${rx}deg) rotateY(${ry}deg) rotateZ(${rz}deg)`;
}

function render3DSkin(variant) {
  const skinUrl = variant === 'starry_3d' ? '/api/assets/xiaoyi_starry_slim.png' : '/api/assets/xiaoyi_slim.png';
  const prevUrl = variant === 'starry_3d' ? '/api/assets/xiaoyi_starry_preview.png' : '/api/assets/xiaoyi_preview.png';
  const studioImg = document.getElementById('studio-img');
  if (studioImg && studioImg.getAttribute('src') !== prevUrl) studioImg.src = prevUrl;
  if (currentSkinUrl === skinUrl) return;
  currentSkinUrl = skinUrl;

  const img = new Image();
  img.crossOrigin = 'anonymous';
  img.onload = () => {
    const rig = document.getElementById('mc-rig');
    if (!rig) return;
    const px = 4.25;
    rig.innerHTML = '';

    // Head pivoted at neck bottom (0, -6.5, 0)
    const head = makePart(px, 0, -6.5, 0);
    head.appendChild(makeCube(img, 8, 8, 8, 0, 0, 0, -4, 0, 1.0, false, px));
    head.appendChild(makeCube(img, 8, 8, 8, 32, 0, 0, -4, 0, 1.08, true, px));

    // Torso centered slightly above pedestal
    const body = makePart(px, 0, -6.5, 0);
    body.appendChild(makeCube(img, 8, 12, 4, 16, 16, 0, 6, 0, 1.0, false, px));
    body.appendChild(makeCube(img, 8, 12, 4, 16, 32, 0, 6, 0, 1.05, true, px));

    // Slim Right Arm pivoted at shoulder (-5.5, -5.0, 0)
    const rArm = makePart(px, -5.5, -5.0, 0);
    rArm.appendChild(makeCube(img, 3, 12, 4, 40, 16, 0, 4.5, 0, 1.0, false, px));

    // Slim Left Arm pivoted at shoulder (5.5, -5.0, 0)
    const lArm = makePart(px, 5.5, -5.0, 0);
    lArm.appendChild(makeCube(img, 3, 12, 4, 32, 48, 0, 4.5, 0, 1.0, false, px));

    // Right & Left Legs pivoted at hip (y = 5.5)
    const rLeg = makePart(px, -2, 5.5, 0);
    rLeg.appendChild(makeCube(img, 4, 12, 4, 0, 16, 0, 6, 0, 1.0, false, px));

    const lLeg = makePart(px, 2, 5.5, 0);
    lLeg.appendChild(makeCube(img, 4, 12, 4, 16, 48, 0, 6, 0, 1.0, false, px));

    rig.append(head, body, rArm, lArm, rLeg, lLeg);
    rigState.parts = { head, body, rArm, lArm, rLeg, lLeg };
    applyPoseFrame(rigState.t);
  };
  img.src = skinUrl;
}

function applyPoseFrame(t) {
  const p = rigState.parts;
  const rig = document.getElementById('mc-rig');
  if (!rig) return;

  let bob = Math.sin(t * 2.0) * 1.8 - 6;
  if (p) {
    const pose = rigState.pose;
    if (pose === 'idle') {
      const sway = Math.sin(t * 1.6);
      setPartRot(p.head, Math.sin(t * 1.1) * 3, Math.sin(t * 0.7) * 5, 0);
      setPartRot(p.rArm, sway * 3.5, 0, 4 + Math.abs(sway) * 2.5);
      setPartRot(p.lArm, -sway * 3.5, 0, -4 - Math.abs(sway) * 2.5);
      setPartRot(p.rLeg, 0, 0, 0);
      setPartRot(p.lLeg, 0, 0, 0);
    } else if (pose === 'walk') {
      const w = Math.sin(t * 5.2);
      bob = Math.abs(Math.cos(t * 5.2)) * -3.5 - 5;
      setPartRot(p.head, 0, Math.sin(t * 2.6) * 4, 0);
      setPartRot(p.rArm, w * 32, 0, 3);
      setPartRot(p.lArm, -w * 32, 0, -3);
      setPartRot(p.rLeg, -w * 34, 0, 0);
      setPartRot(p.lLeg, w * 34, 0, 0);
    } else if (pose === 'wave') {
      const wv = Math.sin(t * 7.5);
      setPartRot(p.head, -3, -8, Math.sin(t * 3.0) * 4);
      setPartRot(p.rArm, 0, 0, 142 + wv * 18);
      setPartRot(p.lArm, 4, 0, -6);
      setPartRot(p.rLeg, 0, 0, 0);
      setPartRot(p.lLeg, 0, 0, 0);
    } else if (pose === 'cheer') {
      const hop = Math.abs(Math.sin(t * 5.6));
      bob = -hop * 10 - 5;
      setPartRot(p.head, -6 + hop * 4, Math.sin(t * 2.8) * 6, 0);
      setPartRot(p.rArm, 0, 0, 152 + Math.sin(t * 6.5) * 12);
      setPartRot(p.lArm, 0, 0, -152 - Math.sin(t * 6.5) * 12);
      setPartRot(p.rLeg, -hop * 12, 0, 5);
      setPartRot(p.lLeg, hop * 12, 0, -5);
    } else if (pose === 'mine') {
      const swing = (Math.sin(t * 7.8) + 1) * 0.5;
      setPartRot(p.head, 8 + swing * 5, -6, 0);
      setPartRot(p.rArm, 42 + swing * 66, -12, 8);
      setPartRot(p.lArm, 18 - swing * 12, 0, -8);
      setPartRot(p.rLeg, 10, 0, 0);
      setPartRot(p.lLeg, -10, 0, 0);
    }
  }
  rig.style.transform = `translateY(${bob}px) rotateX(${rigState.rx}deg) rotateY(${rigState.ry}deg)`;
}

function setStagePose(pose, autoRevertMs = 0) {
  rigState.pose = POSE_LABELS[pose] ? pose : 'idle';
  clearTimeout(rigState.poseRevertTimer);
  document.querySelectorAll('.pose-btn[data-pose]').forEach((b) => {
    b.classList.toggle('active', b.dataset.pose === rigState.pose);
  });
  const mp = document.getElementById('stage-mood-pill');
  if (mp) mp.textContent = POSE_LABELS[rigState.pose] || '呼吸待机';
  applyPoseFrame(rigState.t);
  if (autoRevertMs > 0 && rigState.pose !== 'idle') {
    rigState.poseRevertTimer = setTimeout(() => setStagePose('idle'), autoRevertMs);
  }
}

function toggleAutoSpin() {
  rigState.autoSpin = !rigState.autoSpin;
  const btn = document.getElementById('btn-autospin');
  if (btn) btn.classList.toggle('active', rigState.autoSpin);
}

function toggleStageMode() {
  stageStudioMode = !stageStudioMode;
  document.getElementById('mc-stage').classList.toggle('hidden', stageStudioMode);
  document.getElementById('studio-img').classList.toggle('hidden', !stageStudioMode);
  document.getElementById('stage-hint').classList.toggle('hidden', stageStudioMode);
  document.querySelector('.stage-pedestal').classList.toggle('hidden', stageStudioMode);
  document.getElementById('btn-stage-mode').textContent = stageStudioMode ? '切回 360°' : '影棚四视图';
}

function initStageDrag() {
  const vp = document.getElementById('stage-viewport');
  if (!vp) return;
  const endDrag = () => { rigState.dragging = false; };
  vp.addEventListener('pointerdown', (e) => {
    if (stageStudioMode) return;
    rigState.dragging = true;
    rigState.autoSpin = false;
    document.getElementById('btn-autospin')?.classList.remove('active');
    rigState.lastX = e.clientX;
    rigState.lastY = e.clientY;
    try { vp.setPointerCapture(e.pointerId); } catch {}
  });
  vp.addEventListener('pointermove', (e) => {
    if (!rigState.dragging) return;
    rigState.ry += (e.clientX - rigState.lastX) * 0.72;
    rigState.rx = Math.max(-42, Math.min(34, rigState.rx - (e.clientY - rigState.lastY) * 0.45));
    rigState.lastX = e.clientX;
    rigState.lastY = e.clientY;
    applyPoseFrame(rigState.t);
  });
  vp.addEventListener('pointerup', endDrag);
  vp.addEventListener('pointercancel', endDrag);
  vp.addEventListener('lostpointercapture', endDrag);

  function tick(ts) {
    if (!document.hidden && !stageStudioMode) {
      const dt = rigState.lastTs ? Math.min(0.08, (ts - rigState.lastTs) / 1000) : 0.016;
      rigState.lastTs = ts;
      if (!rigState.dragging) {
        rigState.t += dt;
        if (rigState.autoSpin) rigState.ry += dt * 16;
        applyPoseFrame(rigState.t);
      }
    } else {
      rigState.lastTs = ts;
    }
    animRafId = requestAnimationFrame(tick);
  }
  animRafId = requestAnimationFrame(tick);
}

// ==================== Navigation ====================

function switchTab(name) {
  const tab = VALID_TABS.has(name) ? name : 'overview';
  document.querySelectorAll('.tab-btn').forEach((b) => b.classList.toggle('active', b.dataset.tab === tab));
  document.querySelectorAll('.tab-pane').forEach((p) => p.classList.toggle('active', p.id === `tab-${tab}`));
  if (tab === 'logs') loadLogs();
  if (tab === 'builder') loadSchematics(false);
}

function switchInvTab(tab) {
  currentInvTab = tab;
  document.querySelectorAll('.inv-tab').forEach((b) => b.classList.toggle('active', b.dataset.invtab === tab));
  document.getElementById('inv-pane-backpack').classList.toggle('hidden', tab !== 'backpack');
  document.getElementById('inv-pane-chests').classList.toggle('hidden', tab !== 'chests');
  document.getElementById('inv-pane-craft').classList.toggle('hidden', tab !== 'craft');
}

function toggleWpForm() {
  const el = document.getElementById('wp-add-form');
  if (!el) return;
  const open = el.classList.toggle('hidden') === false;
  if (open && stateCache?.bot?.pos) {
    const pos = stateCache.bot.pos;
    if (!document.getElementById('wp-x').value) document.getElementById('wp-x').value = String(Math.round(pos.x));
    if (!document.getElementById('wp-y').value) document.getElementById('wp-y').value = String(Math.round(pos.y));
    if (!document.getElementById('wp-z').value) document.getElementById('wp-z').value = String(Math.round(pos.z));
  }
}

function toggleMemoryCollapse() {
  memCollapsed = !memCollapsed;
  document.getElementById('memory-body').classList.toggle('hidden', memCollapsed);
  const btn = document.getElementById('btn-mem-toggle');
  if (btn) btn.style.transform = memCollapsed ? 'rotate(-90deg)' : '';
}

// ==================== Form Hydration & Fallback API Cards ====================

function renderFallbackList(cfg) {
  const container = document.getElementById('fallback-list');
  if (!container) return;
  const providers = cfg.fallback_providers || {};
  const order = cfg.fallback_order || Object.keys(providers);
  container.innerHTML = order.map((k) => {
    const p = providers[k] || {};
    const res = fbResults[k];
    let latHtml = p.has_key
      ? '<span class="fb-latency">已配置密钥</span>'
      : '<span class="fb-latency muted">未填密钥</span>';
    if (res) {
      latHtml = res.ok
        ? `<span class="fb-latency mono">${esc(res.latency_ms)}ms · 可用</span>`
        : `<span class="fb-latency err">${esc(res.error || '测速失败')}</span>`;
    }
    return `
      <div class="fb-row" data-fb="${esc(k)}">
        <div class="fb-left">
          <label class="toggle-switch compact sm">
            <input type="checkbox" class="fb-en" ${p.enabled ? 'checked' : ''} />
            <span class="toggle-track"><span class="toggle-thumb"></span></span>
            <span class="toggle-text">${esc(p.label || k)}</span>
          </label>
          ${latHtml}
        </div>
        <input type="text" class="fb-url" value="${esc(p.base_url || '')}" placeholder="Base URL（留空用默认）" />
        <input type="text" class="fb-model" value="${esc(p.model || '')}" placeholder="模型名称" />
        <input type="password" class="fb-key" value="" placeholder="${p.has_key ? '已保存 (' + esc(p.api_key_masked || '***') + ')' : 'API Key（留空不变）'}" />
        <button class="btn sm fb-test-btn" type="button" data-fb-test="${esc(k)}">测速</button>
      </div>
    `;
  }).join('') || '<div class="empty-tip">暂无备用提供商配置。</div>';
}

function hydrateForms(cfg) {
  const intervalSel = document.getElementById('cfg-interval');
  const iv = String(cfg.proactive_interval_sec || 20);
  if (intervalSel && !Array.from(intervalSel.options).some((o) => o.value === iv)) {
    const opt = document.createElement('option');
    opt.value = iv;
    opt.textContent = `自定义 · 每 ${iv} 秒`;
    intervalSel.appendChild(opt);
  }
  document.getElementById('cfg-model').value = cfg.model || 'gemini-helium';
  document.getElementById('cfg-effort').value = cfg.effort || 'medium';
  document.getElementById('cfg-interval').value = iv;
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

  document.getElementById('cfg-survival-reflexes').checked = cfg.survival_reflexes !== undefined ? Boolean(cfg.survival_reflexes) : true;
  document.getElementById('cfg-bot-guard').checked = Boolean(cfg.bot_guard_enabled);
  document.getElementById('cfg-bot-torch').checked = Boolean(cfg.bot_auto_torch);
  document.getElementById('cfg-bot-sleep').checked = Boolean(cfg.bot_auto_sleep);
  document.getElementById('cfg-bot-eat').checked = Boolean(cfg.bot_auto_eat);
  document.getElementById('cfg-bot-chat').checked = Boolean(cfg.bot_chat_reply);
  document.getElementById('cfg-cpm-emotes').checked = Boolean(cfg.cpm_emotes_enabled);
  document.getElementById('cfg-hud-enabled').checked = Boolean(cfg.hud_enabled);
  document.getElementById('cfg-open-panel').checked = Boolean(cfg.open_panel_on_start);
  document.getElementById('cfg-start-muted').checked = Boolean(cfg.start_muted);

  if (cfg.build_mode) document.getElementById('bld-mode').value = cfg.build_mode;
  if (cfg.build_consume_materials !== undefined) document.getElementById('bld-consume').checked = Boolean(cfg.build_consume_materials);
  const bDelay = cfg.build_step_delay_ms ?? cfg.build_delay_ms;
  if (bDelay) {
    document.getElementById('bld-speed').value = String(bDelay);
    document.getElementById('bld-speed-val').textContent = String(bDelay);
  }
  renderFallbackList(cfg);
}

// ==================== Main State Render ====================

function renderState(s) {
  stateCache = s;
  const cfg = s.config || {};
  const bot = s.bot || {};
  const botState = { ...bot, ...(s.bot_state || {}) };
  const env = s.env || {};
  const connected = Boolean(bot.connected || botState.connected);

  if (!formHydrated) {
    hydrateForms(cfg);
    formHydrated = true;
  }

  // Top live dot & status pills
  const dot = document.getElementById('top-live-dot');
  dot.className = 'live-dot ' + (s.phase === 'thinking' ? 'thinking' : s.phase === 'speaking' ? 'speaking' : (s.listening || connected) ? 'on' : '');

  const pBrain = document.getElementById('pill-brain');
  pBrain.textContent = `AGY · ${s.model_label || 'Helium'} ${s.effort_label || 'Med'}`;
  pBrain.className = 'pill info';

  const pMic = document.getElementById('pill-mic');
  pMic.textContent = s.listening ? '持续收音' : '已静音';
  pMic.className = 'pill ' + (s.listening ? 'ok' : '');

  const visionLabel = { smart: connected ? '已省流停看屏' : '智能看屏', always: '始终看屏', off: '已关看屏' }[cfg.vision_mode || 'smart'];
  const pVis = document.getElementById('pill-vision');
  pVis.textContent = visionLabel;
  pVis.className = 'pill ' + (cfg.vision_mode === 'smart' && connected ? 'ok' : cfg.vision_mode === 'always' ? 'warn' : 'soft');

  const pBot = document.getElementById('pill-bot');
  pBot.textContent = connected ? `在线 · ${bot.username || 'Xiaoyi'}` : (bot.starting ? '连接中…' : '未进游戏');
  pBot.className = 'pill ' + (connected ? 'ok' : bot.starting ? 'warn' : '');

  const pCpm = document.getElementById('pill-cpm');
  pCpm.textContent = env.cpm_installed ? 'CPM 26.2 就绪' : '未装 CPM';
  pCpm.className = 'pill ' + (env.cpm_installed ? 'ok' : 'warn');

  const connectBtn = document.getElementById('btn-bot-connect');
  const connectActive = connected || bot.running;
  connectBtn.classList.toggle('connected', connectActive);
  document.getElementById('lbl-bot-connect').textContent = connectActive ? '断开伙伴' : '连接伙伴';
  document.getElementById('ic-bot-connect').innerHTML = `<use href="#${connectActive ? 'i-unlink' : 'i-link'}"/>`;

  document.getElementById('lbl-mic').textContent = s.listening ? '静音 Alt+V' : '开麦 Alt+V';
  document.getElementById('ic-mic').innerHTML = `<use href="#${s.listening ? 'i-mic' : 'i-mic-off'}"/>`;

  // Mood aura synced to bot phase / task
  const vp = document.getElementById('stage-viewport');
  if (vp) {
    let mood = 'idle';
    if (s.phase === 'thinking') mood = 'thinking';
    else if (s.phase === 'speaking') mood = 'speaking';
    else if (bot.buildStatus?.status === 'building') mood = 'building';
    else if (botState.mode === 'guard' && connected) mood = 'combat';
    vp.dataset.mood = mood;
  }

  // Skin stage
  const sv = cfg.skin_variant || 'mint_3d';
  const skinLabelMap = { mint_3d: '3D 薄荷少女（CPM）', starry_3d: '3D 星空裙（CPM）', vanilla_2d: '原版 2D Slim' };
  document.getElementById('stage-variant-label').textContent = skinLabelMap[sv] || sv;
  document.querySelectorAll('.seg-btn[data-skin]').forEach((b) => b.classList.toggle('active', b.dataset.skin === sv));
  render3DSkin(sv);
  document.getElementById('cpm-status-line').textContent = env.cpm_installed
    ? `${env.cpm_filename || 'CPM 26.2'} · 零额外物品`
    : '未装 CPM 26.2 模组';

  // Vitals
  const hp = connected ? Number(bot.hp ?? 20) : 0;
  const food = connected ? Number(bot.food ?? 20) : 0;
  document.getElementById('bar-hp').style.width = connected ? `${Math.max(0, Math.min(100, (hp / 20) * 100))}%` : '0%';
  document.getElementById('val-hp').textContent = connected ? `${hp}/20` : '--';
  document.getElementById('bar-food').style.width = connected ? `${Math.max(0, Math.min(100, (food / 20) * 100))}%` : '0%';
  document.getElementById('val-food').textContent = connected ? `${food}/20` : '--';
  document.getElementById('meta-pos').textContent = connected && bot.pos ? `${Math.round(bot.pos.x)}, ${Math.round(bot.pos.y)}, ${Math.round(bot.pos.z)}` : '未连接';
  document.getElementById('meta-dist').textContent = connected && bot.ownerDist != null ? `${bot.ownerDist} 格` : '--';
  document.getElementById('meta-time').textContent = connected ? (bot.isNight ? '夜晚' : '白天') + (bot.isRaining ? ' · 雨' : '') : (s.save_summary?.time_label || '--');
  document.getElementById('meta-model').textContent = `${s.model_label || 'Helium'} ${s.effort_label || 'Med'}`;

  document.getElementById('btn-guard').classList.toggle('active', connected ? Boolean(bot.guardEnabled) : Boolean(cfg.bot_guard_enabled));

  // Companion Mode, Voice SFX Mode & Vision Mode sync
  const cmode = s.companion_mode || botState.mode || cfg.companion_mode || 'follow';
  document.querySelectorAll('[data-mode]').forEach((b) => b.classList.toggle('active', b.dataset.mode === cmode));
  document.querySelectorAll('[data-cmode]').forEach((b) => b.classList.toggle('active', b.dataset.cmode === cmode));
  const bmPill = document.getElementById('brain-mode-pill');
  if (bmPill) bmPill.textContent = MODE_LABELS[cmode] || cmode;

  const vsfx = s.voice_sfx_mode || cfg.voice_sfx_mode || 'edge_tts';
  document.querySelectorAll('[data-vsfx]').forEach((b) => b.classList.toggle('active', b.dataset.vsfx === vsfx));
  document.querySelectorAll('[data-vision]').forEach((b) => b.classList.toggle('active', b.dataset.vision === (cfg.vision_mode || 'smart')));

  const qsaver = s.quota_saver_mode || cfg.quota_saver_mode || 'balanced';
  document.querySelectorAll('[data-qsaver]').forEach((b) => b.classList.toggle('active', b.dataset.qsaver === qsaver));

  // v5.0: One-click Scene Presets active highlight (Overview + Brain mirror)
  const activePreset = s.active_preset || cfg.active_preset || 'co_op';
  document.querySelectorAll('[data-preset]').forEach((b) => b.classList.toggle('active', b.dataset.preset === activePreset));

  // v5.0: Context Compaction & Persistent Eco Worker telemetry
  const ctx = s.context_stats || {};
  const ctxTurn = Number(ctx.turn_count || 0);
  const ctxMax = Math.max(12, Number(ctx.max_turns || cfg.auto_compact_turns || 36));
  const ctxComp = Number(ctx.compaction_count || 0);
  const ctxEco = Number(ctx.eco_turns || 0);
  const ctxSub = document.getElementById('ctx-status-sub');
  if (ctxSub) {
    ctxSub.textContent = `当前上下文：${ctxTurn} / ${ctxMax} 轮 · 自动压缩 ${ctxComp} 次${ctx.has_summary ? '（已挂载交接摘要）' : ''}`;
  }
  const ctxBar = document.getElementById('ctx-prog-bar');
  if (ctxBar) ctxBar.style.width = `${Math.min(100, Math.round((ctxTurn / ctxMax) * 100))}%`;
  const ctxEcoPill = document.getElementById('ctx-eco-pill');
  if (ctxEcoPill) ctxEcoPill.textContent = `持久副脑 ${ctxEco} 轮`;

  // v5.0: Bilibili Cookie status badge (masked only)
  const ckBadge = document.getElementById('bili-cookie-badge');
  if (ckBadge) {
    const hasCk = Boolean(cfg.has_bilibili_cookie);
    ckBadge.textContent = hasCk ? '已配置 Cookie' : '未配置';
    ckBadge.className = 'pill ' + (hasCk ? 'ok' : 'soft');
  }

  // v5.0: Live 2D Tactical Radar
  drawRadar(botState.radar || bot.radar || null, Boolean(botState.inDeepDark || bot.inDeepDark), connected);

  const qStats = s.quota_stats || {};
  const qPill = document.getElementById('quota-stats-pill');
  if (qPill) {
    const localN = Number(qStats.local_0ms_handled || 0) + Number(qStats.vision_skipped_idle || 0);
    const savedChars = Number(qStats.delta_chars_saved || 0);
    const ecoN = Number(qStats.eco_routed || 0);
    const cacheN = Number(qStats.cache_read || 0);
    qPill.textContent = (localN || savedChars || ecoN || cacheN)
      ? `省 ${localN} 次 · 省字 ${savedChars} · 缓存 ${cacheN}`
      : '省流统计待命中';
  }

  // Reflex & Combat stats pill in Bot tab
  const rStats = botState.reflex_stats || {};
  const cStats = botState.combat_stats || {};
  const rPill = document.getElementById('reflex-stats-pill');
  if (rPill) {
    const dodges = Number(rStats.creeperDodges || 0);
    const lava = Number(rStats.lavaEscapes || 0);
    const dd = Number(rStats.deepDarkAvoids || 0);
    const mlg = Number(rStats.mlgSaves || 0);
    const kills = Number(cStats.kills || 0);
    rPill.textContent = (dodges || lava || dd || mlg || kills)
      ? `防爆 ${dodges} · 水桶 ${mlg} · 深暗 ${dd} · 战果 ${kills}`
      : '避险与战神待命中';
  }

  // Multi-Step Plan Timeline
  renderPlanTimeline(s, bot, botState, cfg, connected);

  // Waypoints & Memory Notes
  renderWaypoints(s.waypoints || []);
  renderMemoryNotes(s.memory_notes || []);

  // 3-Way Inventory
  renderBackpackSection(s, bot, connected);
  renderSharedChests(s.shared_chests || []);
  renderCraftSuggestions(s.craft_suggestions || []);

  // Chat Feed (only update DOM when changed & preserve scroll position if user scrolled up!)
  renderChatFeed(s.chat_history || []);

  // LAN / ViaProxy / Telemetry
  const lanPill = document.getElementById('lan-detect-pill');
  if (s.detected_lan_port) {
    lanPill.textContent = `发现局域网端口 ${s.detected_lan_port}（点击应用）`;
    lanPill.className = 'pill ok clickable';
    const portInp = document.getElementById('cfg-bot-port');
    if (portInp && document.activeElement !== portInp && Number(portInp.value) === 25565) {
      portInp.value = String(s.detected_lan_port);
    }
  } else {
    lanPill.textContent = '未检测到局域网开放（可手填）';
    lanPill.className = 'pill soft clickable';
  }

  const vpReady = env.viaproxy?.ready;
  document.getElementById('vp-status-line').textContent =
    `Node.js: ${env.bot_deps_installed ? '就绪' : '缺依赖'} · ViaProxy 3.5.1: ${vpReady ? '就绪' : '需下载'} · Java: ${env.viaproxy?.java_path ? '就绪' : '缺失'}`;

  const usage = s.last_usage || {};
  const cacheTok = usage.cache_read_tokens || usage.cached_tokens || 0;
  const usageTxt = usage.duration_sec != null
    ? `${usage.engine || 'AGY'} · ${usage.duration_sec}s · 缓存 ${cacheTok} tok`
    : '等待首次对话遥测…';
  document.getElementById('usage-mini').textContent = usageTxt;
  document.getElementById('telemetry-line').textContent = usageTxt;

  renderBuildStatus(bot.buildStatus || null, s.build_checkpoint || null);
  renderDiagnostics(s, botState, connected);
}

function renderPlanTimeline(s, bot, botState, cfg, connected) {
  const taskSum = document.getElementById('task-summary');
  const taskSteps = document.getElementById('task-steps');
  const steps = botState.plan_steps || bot.taskSteps || [];
  const sig = JSON.stringify({
    connected,
    active: bot.activeTask?.detail || bot.activeTask?.name || '',
    steps,
    recent: bot.recentTasks || [],
  });
  document.getElementById('vision-hint-pill').textContent = connected && cfg.vision_mode === 'smart'
    ? '已省流停截屏'
    : ({ smart: '智能省流', always: '始终看屏', off: '关闭看屏' }[cfg.vision_mode || 'smart']);

  if (sig === lastTaskSig) return;
  lastTaskSig = sig;

  if (steps.length) {
    taskSum.textContent = bot.activeTask
      ? `正在执行：${bot.activeTask.detail || bot.activeTask.name}`
      : '多步计划执行进度';
    taskSteps.innerHTML = steps.map((st, idx) => {
      const stCls = ['done', 'active', 'failed'].includes(st.status) ? st.status : 'pending';
      const sym = stCls === 'done' ? '✓' : stCls === 'active' ? '●' : stCls === 'failed' ? '!' : String(idx + 1);
      const label = st.title || st.text || st.action || `步骤 ${idx + 1}`;
      const conn = idx < steps.length - 1
        ? `<span class="tl-conn ${stCls === 'done' ? 'done' : ''}"></span>`
        : '';
      return `<div class="tl-node ${stCls}" title="${esc(st.error || label)}"><span class="tl-dot">${sym}</span><span>${esc(label)}</span></div>${conn}`;
    }).join('');
  } else if (connected) {
    taskSum.textContent = '实体在线空闲 · 语音、指令或右上角一键流程随时触发';
    const rec = (bot.recentTasks || []).slice(0, 4);
    taskSteps.innerHTML = rec.length
      ? rec.map((r, i) => `<div class="tl-node done"><span class="tl-dot">✓</span><span>${esc(r.text || r.title)}</span></div>${i < rec.length - 1 ? '<span class="tl-conn done"></span>' : ''}`).join('')
      : '<div class="empty-tip">暂无进行中的计划。点击右上角流程标签（筹备铁工具 / 整理共享箱 / 回基地休整）即可开始。</div>';
  } else {
    taskSum.textContent = '实体未连接 · 当前以桌面陪玩模式运行';
    taskSteps.innerHTML = '<div class="empty-tip">打开 MC「对局域网开放」后点击右上角「连接伙伴」，即可同步多步计划与实时背包。</div>';
  }
}

function renderWaypoints(wps) {
  const el = document.getElementById('waypoints-list');
  if (!el) return;
  const sig = JSON.stringify(wps);
  if (sig === lastWpSig) return;
  lastWpSig = sig;
  if (!wps.length) {
    el.innerHTML = '<div class="empty-tip">尚未记录传送点，点「设家」或「+ 添加」。</div>';
    return;
  }
  el.innerHTML = wps.map((wp) => {
    const dimKey = String(wp.dimension || 'overworld').replace(/^minecraft:/, '');
    const dimCls = dimKey.includes('nether') ? 'nether' : dimKey.includes('end') ? 'end' : '';
    const dimTxt = DIM_LABELS[wp.dimension] || DIM_LABELS[dimKey] || dimKey;
    const coord = `${Math.round(wp.x ?? 0)}, ${Math.round(wp.y ?? 64)}, ${Math.round(wp.z ?? 0)}`;
    return `
      <div class="wp-chip" data-wp-go="${esc(wp.name)}" title="点击让晓伊前往「${esc(wp.name)}」">
        <div class="wp-chip-main">
          <span class="wp-dim ${dimCls}">${esc(dimTxt)}</span>
          <strong>${esc(wp.name)}</strong>
          <span class="wp-coord mono">${esc(coord)}</span>
        </div>
        <button class="mini-del" type="button" data-wp-del="${esc(wp.name)}" title="删除传送点">${svgIcon('i-cross', 'ic xs')}</button>
      </div>
    `;
  }).join('');
}

function renderMemoryNotes(notes) {
  const el = document.getElementById('memory-list');
  const cnt = document.getElementById('memory-count');
  if (cnt) cnt.textContent = String(notes.length);
  if (!el) return;
  const sig = JSON.stringify(notes);
  if (sig === lastMemSig) return;
  lastMemSig = sig;
  if (!notes.length) {
    el.innerHTML = '<div class="empty-tip">暂无长期记忆便签，添加后跨重启持久保留。</div>';
    return;
  }
  el.innerHTML = notes.slice(-16).reverse().map((n) => `
    <div class="mem-item">
      <div class="mem-left">
        <span class="mem-tag">${esc(n.tag || '备注')}</span>
        <span class="mem-text" title="${esc(n.text)}">${esc(n.text)}</span>
      </div>
      <button class="mini-del" type="button" data-mem-del="${esc(n.id)}" title="删除便签">${svgIcon('i-trash', 'ic xs')}</button>
    </div>
  `).join('');
}

function renderBackpackSection(s, bot, connected) {
  const saveEl = document.getElementById('save-overview');
  const bpEl = document.getElementById('backpack-section');
  const scanBtn = document.getElementById('btn-scan-chests');
  const eqBtn = document.getElementById('btn-equip-best');
  scanBtn.classList.toggle('hidden', !connected);
  eqBtn.classList.toggle('hidden', !connected);

  if (connected) {
    saveEl.classList.add('hidden');
    bpEl.classList.remove('hidden');
    const inv = bot.inventory || [];
    const filledCnt = inv.filter(Boolean).length;
    document.getElementById('inv-subtitle').textContent = `来自实体伙伴 ${bot.username || 'Xiaoyi'} 的实时状态（零额外物品）`;
    document.getElementById('inv-count').textContent = `${filledCnt}/36 格`;

    const eqSlots = [
      ['头盔', 'i-helmet', bot.armor?.[0]],
      ['胸甲', 'i-chestplate', bot.armor?.[1]],
      ['护腿', 'i-legs', bot.armor?.[2]],
      ['靴子', 'i-boots', bot.armor?.[3]],
      ['副手', 'i-shield', bot.offhand],
      ['主手', 'i-sword', bot.heldItem],
    ];
    document.getElementById('equip-strip').innerHTML = eqSlots.map(([lbl, ic, it]) => {
      const cat = it ? classifyItem(it.name) : '';
      const nm = it ? zhItemName(it.name, it.displayName) : '空';
      const tip = it ? `${nm} (${it.name})` : `${lbl}（空）`;
      return `
        <div class="slot ${it ? 'filled' : ''}" data-cat="${cat}" title="${esc(tip)}">
          <span class="s-lbl">${svgIcon(ic, 'ic xs')}${lbl}</span>
          <span class="s-name">${esc(nm)}</span>
        </div>
      `;
    }).join('');

    document.getElementById('inv-grid').innerHTML = inv.map((it) => {
      if (!it) return '<div class="slot"></div>';
      const nm = zhItemName(it.name, it.displayName);
      const cat = classifyItem(it.name);
      return `
        <div class="slot filled" data-cat="${cat}" title="${esc(nm + ' · ' + it.name + ' ×' + it.count)}">
          <span class="s-name">${esc(nm)}</span>
          <span class="s-cnt mono">×${it.count}</span>
        </div>
      `;
    }).join('');
  } else {
    bpEl.classList.add('hidden');
    saveEl.classList.remove('hidden');
    document.getElementById('inv-subtitle').textContent = '实体上线后切换为 36 格实时背包；离线期间展示只读存档速览';
    document.getElementById('inv-count').textContent = '只读模式';
    const svInfo = s.save_summary || {};
    saveEl.innerHTML = [
      ['当前存档', svInfo.world_name || '未检测到'],
      ['游戏天数', svInfo.day != null ? `第 ${svInfo.day} 天` : '--'],
      ['世界天气', svInfo.weather || '--'],
      ['玩家坐标', svInfo.coords || '--'],
    ].map(([k, v]) => `<div class="save-stat"><span>${esc(k)}</span><strong class="mono">${esc(v)}</strong></div>`).join('');
  }
}

function renderSharedChests(chests) {
  const lbl = document.getElementById('lbl-inv-chests');
  if (lbl) lbl.textContent = `共享箱子 (${chests.length})`;
  const el = document.getElementById('shared-chests-grid');
  if (!el) return;
  const sig = JSON.stringify(chests);
  if (sig === lastChestSig) return;
  lastChestSig = sig;
  if (!chests.length) {
    el.innerHTML = '<div class="empty-tip">尚未扫描到附近共享箱子。实体在线时点击「扫描箱子」建立箱库索引。</div>';
    return;
  }
  el.innerHTML = chests.map((ch) => {
    const dim = DIM_LABELS[ch.dimension] || ch.dimension || '主世界';
    const itemsHtml = (ch.items || []).slice(0, 10).map((it) =>
      `<span class="chest-pill" title="${esc(it.name)}">${esc(zhItemName(it.name, it.name_zh))}<b class="mono">×${it.count}</b></span>`
    ).join('') || '<span class="empty-tip">空箱</span>';
    return `
      <div class="chest-card">
        <div class="chest-head">
          <span class="mono">${svgIcon('i-chest', 'ic xs')} ${Math.round(ch.x)}, ${Math.round(ch.y)}, ${Math.round(ch.z)}</span>
          <span class="wp-dim">${esc(dim)}</span>
        </div>
        <div class="chest-items">${itemsHtml}</div>
      </div>
    `;
  }).join('');
}

function renderCraftSuggestions(list) {
  const lbl = document.getElementById('lbl-inv-craft');
  if (lbl) {
    const readyCnt = list.filter((x) => x.can_craft).length;
    lbl.textContent = readyCnt ? `可合成 (${readyCnt})` : '可合成推荐';
  }
  const el = document.getElementById('craft-list');
  if (!el) return;
  const sig = JSON.stringify(list);
  if (sig === lastCraftSig) return;
  lastCraftSig = sig;
  if (!list.length) {
    el.innerHTML = '<div class="empty-tip">暂无合成推荐，实体在线后自动结合背包与共享箱计算。</div>';
    return;
  }
  el.innerHTML = list.map((it) => {
    const missingText = it.can_craft
      ? '材料齐全，可立即递归合成'
      : `缺：${Array.isArray(it.missing) ? it.missing.join('、') : (it.missing || '若干材料')}`;
    return `
      <div class="craft-card ${it.can_craft ? 'ready' : ''}">
        <div class="craft-top">
          <strong>${esc(it.name_zh || zhItemName(it.id))}</strong>
          <button class="btn xs ${it.can_craft ? 'primary' : ''}" type="button" data-craft-id="${esc(it.id)}">
            ${it.can_craft ? '一键合成' : '补齐合成'}
          </button>
        </div>
        <div class="craft-miss">${esc(missingText)}</div>
      </div>
    `;
  }).join('');
}

function renderChatFeed(hist) {
  const feed = document.getElementById('chat-feed');
  if (!feed || !hist.length) return;
  const slice = hist.slice(-30);
  const sig = JSON.stringify(slice);
  if (sig === lastChatSig) return;
  const nearBottom = (feed.scrollHeight - feed.scrollTop - feed.clientHeight) < 48;
  lastChatSig = sig;
  feed.innerHTML = slice.map((m) => `
    <div class="bubble ${esc(m.role)}">
      <div class="bubble-meta">
        <span>${esc(m.speaker || (m.role === 'user' ? '你' : '晓伊'))}</span>
        <span class="mono">${esc(m.meta || m.time || '')}</span>
      </div>
      <div>${esc(m.text)}</div>
    </div>
  `).join('');
  if (nearBottom) feed.scrollTop = feed.scrollHeight;
}

// ==================== Diagnostics & Color-Coded Logs ====================

function renderDiagnostics(s, botState, connected) {
  const grid = document.getElementById('diag-grid');
  if (!grid) return;
  const env = s.env || {};
  const cfg = s.config || {};
  const bot = s.bot || {};
  const rStats = botState.reflex_stats || {};
  const reflexOn = (s.survival_reflexes !== undefined ? s.survival_reflexes : cfg.survival_reflexes) !== false;
  const chestCnt = (s.shared_chests || []).length;

  const cards = [
    ['i-cpu', 'AGY 主脑', `${s.model_label || 'Helium'} ${s.effort_label || 'Med'}`, 'ok'],
    ['i-mic', '麦克风输入', env.mic_error ? env.mic_error : (env.mic_ready ? (env.mic_device || '已就绪') : '静音待机'), env.mic_error ? 'err' : (env.mic_ready ? 'ok' : 'warn')],
    ['i-cube', 'CPM 3D 模组', env.cpm_installed ? (env.cpm_filename || '已安装') : '未安装', env.cpm_installed ? 'ok' : 'warn'],
    ['i-server', 'ViaProxy 3.5.1', env.viaproxy?.ready ? 'Java + JAR 就绪' : '缺少 JAR 或 Java', env.viaproxy?.ready ? 'ok' : 'err'],
    ['i-plug', 'Mineflayer 依赖', env.bot_deps_installed ? '已就绪（零额外物品）' : '未安装依赖', env.bot_deps_installed ? 'ok' : 'err'],
    ['i-folder', '本地投影库', `${env.schematics_count ?? 0} 个投影文件`, 'ok'],
    ['i-eye', '智能看屏策略', { smart: connected ? '联机已省流停屏' : '离线看屏中', always: '始终看屏', off: '已关闭' }[cfg.vision_mode || 'smart'], 'ok'],
    ['i-link', '实体连接状态', connected ? `在线 (${bot.username || 'Xiaoyi'})` : (bot.lastError || '未连接'), connected ? 'ok' : (bot.lastError ? 'err' : 'warn')],
    ['i-shield', '生存反射 / 共享箱', `${reflexOn ? '守护开' : '守护关'} · ${chestCnt} 箱 · 防爆 ${rStats.creeperDodges || 0}`, reflexOn ? 'ok' : 'warn'],
  ];

  const sig = JSON.stringify(cards);
  if (sig === lastDiagSig) return;
  lastDiagSig = sig;

  const okCnt = cards.filter((c) => c[3] === 'ok').length;
  const sumPill = document.getElementById('diag-summary-pill');
  if (sumPill) {
    sumPill.textContent = `${okCnt}/${cards.length} 项正常`;
    sumPill.className = 'pill mono ' + (okCnt === cards.length ? 'ok' : okCnt >= 6 ? 'warn' : 'err');
  }

  grid.innerHTML = cards.map(([ic, k, v, cls]) => `
    <div class="diag-item ${cls}">
      <div class="diag-ic">${svgIcon(ic, 'ic')}</div>
      <div class="diag-body">
        <span>${esc(k)}</span>
        <strong title="${esc(v)}">${esc(v)}</strong>
      </div>
    </div>
  `).join('');
}

function classifyLogLine(line) {
  const s = String(line || '');
  if (/\b(ERROR|ERR|EXCEPTION|TRACEBACK|FATAL|FAIL)\b|错误|失败/i.test(s)) return 'ERROR';
  if (/\b(WARN|WARNING)\b|警告/i.test(s)) return 'WARN';
  if (/\bDEBUG\b/i.test(s)) return 'DEBUG';
  return 'INFO';
}

function formatLogDisplay(line) {
  return String(line || '')
    .replace(/^(\[[^\]]+\]\s+)(?:INFO|WARN|WARNING|ERROR|ERR|DEBUG)\s+/i, '$1')
    .replace(/^(?:INFO|WARN|WARNING|ERROR|ERR|DEBUG)\s+/i, '');
}

function renderLogs() {
  const box = document.getElementById('log-box');
  if (!box) return;
  const filtered = cachedLogLines.filter((ln) => currentLogFilter === 'ALL' || classifyLogLine(ln) === currentLogFilter);
  if (!filtered.length) {
    box.innerHTML = '<div class="empty-tip">当前筛选条件下暂无日志。</div>';
    return;
  }
  box.innerHTML = filtered.map((ln) => {
    const lvl = classifyLogLine(ln);
    return `<div class="log-line ${lvl}"><span class="log-badge">${lvl}</span><span class="log-txt">${esc(formatLogDisplay(ln))}</span></div>`;
  }).join('');
  box.scrollTop = box.scrollHeight;
}

function setLogFilter(lvl) {
  currentLogFilter = lvl;
  document.querySelectorAll('.lf-btn').forEach((b) => b.classList.toggle('active', b.dataset.lvl === lvl));
  renderLogs();
}

async function loadLogs() {
  try {
    const d = await api('/api/logs?limit=150');
    cachedLogLines = d.lines || [];
    renderLogs();
  } catch {}
}

// ==================== Blueprint & Schematic Builder ====================

function renderBuildStatus(bs, ckpt) {
  const banner = document.getElementById('build-checkpoint-banner');
  if (banner) {
    const showCkpt = ckpt && (!bs || ['idle', 'cancelled', 'done'].includes(bs.status));
    banner.classList.toggle('hidden', !showCkpt);
    if (showCkpt) {
      document.getElementById('ckpt-title').textContent = `发现未完成建造：「${ckpt.name}」`;
      document.getElementById('ckpt-desc').textContent = `已保存至 ${ckpt.startIndex}/${ckpt.totalBlocks} 块，点击可断点续建`;
    }
  }
  const pill = document.getElementById('build-state-pill');
  if (!pill) return;
  const statusMap = {
    idle: ['空闲', 'soft'],
    building: ['施工中', 'ok'],
    paused: ['已暂停', 'warn'],
    missing_materials: ['缺材料暂停', 'warn'],
    done: ['建造完成', 'ok'],
    cancelled: ['已取消', 'soft'],
    error: ['建造出错', 'err'],
  };
  const st = bs?.status || 'idle';
  const [lbl, cls] = statusMap[st] || [st, 'soft'];
  pill.textContent = lbl;
  pill.className = 'pill ' + cls;

  const total = Number(bs?.totalBlocks || 0);
  const idx = Number(bs?.currentIndex || 0);
  const pct = total > 0 ? Math.min(100, Math.round((idx / total) * 100)) : 0;
  document.getElementById('bld-prog-bar').style.width = `${pct}%`;
  document.getElementById('bld-prog-pct').textContent = `${pct}%`;
  document.getElementById('bld-prog-text').textContent =
    bs?.lastMessage || (total > 0 ? `第 ${(bs.currentLayer || 0) + 1}/${bs.totalLayers || 1} 层 · ${idx}/${total} 块` : '等待开始施工');
}

async function loadSchematics(force = false) {
  if (schCatalogLoaded && !force) return;
  try {
    const d = await api('/api/schematics');
    schCatalogLoaded = true;
    const filesEl = document.getElementById('sch-files-list');
    const files = d.files || [];
    filesEl.innerHTML = files.length
      ? files.map((f) => `
          <button class="bp-item" type="button" data-bp-source="${esc(f.source)}" data-bp-id="${esc(f.id)}">
            <strong>${esc(f.name)}</strong>
            <span>${esc(f.kind)} · ${esc(f.size_kb)} KB</span>
          </button>
        `).join('')
      : '<div class="empty-tip">暂未扫描到投影文件，可拖入 .litematic 或用 AI 生成。</div>';

    const presetsEl = document.getElementById('sch-presets-list');
    presetsEl.innerHTML = (d.presets || []).map((p) => `
      <button class="bp-item" type="button" data-bp-source="preset" data-bp-id="${esc(p.id)}">
        <strong>${esc(p.name)}</strong>
        <span class="mono">${esc(p.category)} · ${p.size.x}×${p.size.y}×${p.size.z} · ${p.total_blocks} 块</span>
      </button>
    `).join('');

    if (!currentBp && files.length) {
      selectBlueprint(files[0].source, files[0].id);
    } else if (!currentBp && (d.presets || []).length) {
      selectBlueprint('preset', d.presets[0].id);
    }
  } catch (e) {
    toast('读取投影列表失败：' + e.message, true);
  }
}

function renderBlueprintMaterials(mats) {
  const el = document.getElementById('bp-materials');
  if (!el) return;
  if (!mats.length) {
    el.innerHTML = '<div class="empty-tip">无材料需求</div>';
    return;
  }
  el.innerHTML = mats.map((m) => {
    const key = String(m.id || '').replace(/^minecraft:/, '');
    const d = currentMatDiff[key] || currentMatDiff[m.id] || null;
    if (d) {
      const rawSt = String(d.status || '').toLowerCase();
      const st = (rawSt === 'ok' || rawSt === 'enough') ? 'enough' : rawSt === 'partial' ? 'partial' : 'missing';
      const have = Number(d.have_bot || 0) + Number(d.have_chest || 0);
      const tip = `背包 ${d.have_bot || 0} + 箱子 ${d.have_chest || 0} / 需求 ${d.need || m.count}`;
      return `<span class="mat-chip diff-${st}" title="${esc(tip)}">${esc(d.zh || m.zh)}<b class="mono">×${m.count}</b><span class="diff-badge mono">${have}/${d.need || m.count}</span></span>`;
    }
    return `<span class="mat-chip">${esc(m.zh)}<b class="mono">×${m.count}</b></span>`;
  }).join('');
}

async function fetchMaterialDiff(source, id, rotation) {
  try {
    const out = await api('/api/schematics/material_diff', {
      method: 'POST',
      body: JSON.stringify({ source, id, rotation }),
    });
    if (out.ok && Array.isArray(out.items)) {
      const map = {};
      for (const it of out.items) {
        map[String(it.id || '').replace(/^minecraft:/, '')] = it;
      }
      currentMatDiff = map;
      if (currentBp?.summary?.materials) renderBlueprintMaterials(currentBp.summary.materials);
    }
  } catch {
    // Gracefully skip if backend endpoint not enabled yet
  }
}

async function selectBlueprint(source, id, rotation = 0) {
  document.querySelectorAll('.bp-item').forEach((b) => {
    b.classList.toggle('active', b.dataset.bpId === id && b.dataset.bpSource === source);
  });
  document.querySelectorAll('.rot-group .seg-btn').forEach((b) => {
    b.classList.toggle('active', Number(b.dataset.rot) === rotation);
  });
  try {
    const out = await api('/api/schematics/inspect', {
      method: 'POST',
      body: JSON.stringify({ source, id, rotation, y: 0 }),
    });
    const bp = out.blueprint;
    currentBp = { source, id, rotation, summary: bp, layer: bp.layer_slice };
    currentMatDiff = {};
    document.getElementById('bp-title').textContent = bp.name;
    document.getElementById('bp-meta').textContent = bp.description || `${bp.author ? '作者 ' + bp.author + ' · ' : ''}${bp.source === 'preset' ? '内置已校验蓝图' : '投影文件'}`;
    document.getElementById('bp-size-pill').textContent = `${bp.size.x} × ${bp.size.y} × ${bp.size.z}`;
    document.getElementById('bp-block-count').textContent = `共 ${bp.total_blocks} 块`;

    const warnEl = document.getElementById('bp-warn-line');
    if (bp.entity_count > 0 || bp.tile_entity_count > 0) {
      warnEl.classList.remove('hidden');
      warnEl.textContent = `提示：含 ${bp.tile_entity_count || 0} 个方块实体（箱子/漏斗/熔炉）与 ${bp.entity_count || 0} 个实体（矿车/盔甲架等需手动补放）`;
    } else {
      warnEl.classList.add('hidden');
    }

    const slider = document.getElementById('layer-slider');
    slider.max = Math.max(0, (bp.size.y || 1) - 1);
    slider.value = 0;
    document.getElementById('layer-label').textContent = `Y 层：1 / ${Math.max(1, bp.size.y || 1)}`;
    drawLayerCanvas(bp.layer_slice);
    renderBlueprintMaterials(bp.materials || []);
    fetchMaterialDiff(source, id, rotation);
  } catch (e) {
    toast('解析蓝图失败：' + e.message, true);
  }
}

function setBpRotation(deg) {
  if (!currentBp) return;
  selectBlueprint(currentBp.source, currentBp.id, deg);
}

let layerTimer = null;
function onLayerSliderChange(yVal) {
  if (!currentBp) return;
  const y = Number(yVal);
  const total = Math.max(1, currentBp.summary?.size?.y || 1);
  document.getElementById('layer-label').textContent = `Y 层：${y + 1} / ${total}`;
  clearTimeout(layerTimer);
  layerTimer = setTimeout(async () => {
    try {
      const out = await api('/api/schematics/layer', {
        method: 'POST',
        body: JSON.stringify({ source: currentBp.source, id: currentBp.id, rotation: currentBp.rotation, y }),
      });
      currentBp.layer = out.layer;
      drawLayerCanvas(out.layer);
    } catch {}
  }, 60);
}

function renderLayerLegend(cells) {
  const el = document.getElementById('layer-legend');
  if (!el) return;
  const seen = new Map();
  for (const c of cells || []) {
    const label = c[3] || c[2];
    if (label && !seen.has(label)) seen.set(label, c[2] || '#64748b');
    if (seen.size >= 8) break;
  }
  el.innerHTML = Array.from(seen.entries()).map(([nm, col]) =>
    `<span class="leg-chip"><i class="leg-swatch" style="background:${esc(col)}"></i>${esc(nm)}</span>`
  ).join('');
}

function drawLayerCanvas(layer) {
  const cv = document.getElementById('layer-canvas');
  if (!cv || !layer) return;
  const ctx = cv.getContext('2d');
  const tc = getThemeColors();
  const W = cv.width, H = cv.height;

  ctx.fillStyle = tc.canvasBg;
  ctx.fillRect(0, 0, W, H);

  const bw = Math.max(1, layer.width || 1);
  const bd = Math.max(1, layer.depth || 1);
  const pad = 20;
  const cell = Math.max(4, Math.min(30, Math.floor(Math.min((W - pad * 2) / bw, (H - pad * 2) / bd))));
  const ox = Math.floor((W - bw * cell) / 2);
  const oz = Math.floor((H - bd * cell) / 2);

  // Drafting gridlines
  ctx.strokeStyle = tc.grid;
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let gx = 0; gx <= bw; gx++) {
    ctx.moveTo(ox + gx * cell + 0.5, oz);
    ctx.lineTo(ox + gx * cell + 0.5, oz + bd * cell);
  }
  for (let gz = 0; gz <= bd; gz++) {
    ctx.moveTo(ox, oz + gz * cell + 0.5);
    ctx.lineTo(ox + bw * cell, oz + gz * cell + 0.5);
  }
  ctx.stroke();

  // Bounding border
  ctx.strokeStyle = tc.border;
  ctx.lineWidth = 1.5;
  ctx.strokeRect(ox - 0.5, oz - 0.5, bw * cell + 1, bd * cell + 1);

  // Ghost footprint elevation silhouette
  if (layer.footprint && layer.footprint.length) {
    ctx.fillStyle = tc.ghost;
    for (const [fx, fz] of layer.footprint) {
      ctx.fillRect(ox + fx * cell + 1, oz + fz * cell + 1, Math.max(1, cell - 2), Math.max(1, cell - 2));
    }
  }

  // Blocks with crisp subtle bevel highlight
  for (const c of layer.cells || []) {
    const [x, z, col] = c;
    const bx = ox + x * cell;
    const bz = oz + z * cell;
    const sz = Math.max(1, cell - (cell > 6 ? 1 : 0));
    ctx.fillStyle = col || '#64748b';
    ctx.fillRect(bx, bz, sz, sz);
    if (cell >= 10) {
      ctx.fillStyle = 'rgba(255,255,255,0.16)';
      ctx.fillRect(bx, bz, sz, 2);
      ctx.fillStyle = 'rgba(0,0,0,0.18)';
      ctx.fillRect(bx, bz + sz - 2, sz, 2);
    }
  }

  // Active hover crosshair
  if (hoverCell && hoverCell.gx >= 0 && hoverCell.gx < bw && hoverCell.gz >= 0 && hoverCell.gz < bd) {
    const cx = ox + hoverCell.gx * cell;
    const cz = oz + hoverCell.gz * cell;
    ctx.strokeStyle = tc.cross;
    ctx.lineWidth = 1.5;
    ctx.strokeRect(cx + 0.5, cz + 0.5, cell - 1, cell - 1);
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(cx + cell / 2, oz);
    ctx.lineTo(cx + cell / 2, oz + bd * cell);
    ctx.moveTo(ox, cz + cell / 2);
    ctx.lineTo(ox + bw * cell, cz + cell / 2);
    ctx.stroke();
    ctx.setLineDash([]);
  }

  layerMeta = { cell, ox, oz, bw, bd, cells: layer.cells || [] };
  renderLayerLegend(layer.cells || []);

  if (!(layer.cells || []).length) {
    ctx.fillStyle = tc.text;
    ctx.font = '13px "HarmonyOS Sans SC", "Microsoft YaHei UI", sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText('该层全为空气', W / 2, H / 2);
  }
}

function initLayerHoverAndDrop() {
  const cv = document.getElementById('layer-canvas');
  const tip = document.getElementById('layer-tooltip');
  const readout = document.getElementById('layer-readout');
  if (cv && tip) {
    cv.addEventListener('mousemove', (e) => {
      if (!layerMeta) return;
      const rect = cv.getBoundingClientRect();
      const mx = ((e.clientX - rect.left) / rect.width) * cv.width;
      const my = ((e.clientY - rect.top) / rect.height) * cv.height;
      const gx = Math.floor((mx - layerMeta.ox) / layerMeta.cell);
      const gz = Math.floor((my - layerMeta.oz) / layerMeta.cell);
      if (gx >= 0 && gx < layerMeta.bw && gz >= 0 && gz < layerMeta.bd) {
        hoverCell = { gx, gz };
        if (readout) {
          readout.textContent = `X:${gx}  Z:${gz}`;
          readout.classList.remove('hidden');
        }
        const hit = layerMeta.cells.find((c) => c[0] === gx && c[1] === gz);
        if (hit) {
          tip.textContent = `(${gx}, ${gz}) ${hit[3]}`;
          tip.classList.remove('hidden');
        } else {
          tip.classList.add('hidden');
        }
      } else {
        hoverCell = null;
        tip.classList.add('hidden');
        readout?.classList.add('hidden');
      }
      if (currentBp?.layer) drawLayerCanvas(currentBp.layer);
    });
    cv.addEventListener('mouseleave', () => {
      hoverCell = null;
      tip.classList.add('hidden');
      readout?.classList.add('hidden');
      if (currentBp?.layer) drawLayerCanvas(currentBp.layer);
    });
  }

  const dz = document.getElementById('drop-zone');
  if (dz) {
    dz.addEventListener('dragover', (e) => { e.preventDefault(); dz.classList.add('drag'); });
    dz.addEventListener('dragleave', () => dz.classList.remove('drag'));
    dz.addEventListener('drop', (e) => {
      e.preventDefault();
      dz.classList.remove('drag');
      if (e.dataTransfer?.files?.[0]) uploadSchematicFile(e.dataTransfer.files[0]);
    });
  }
}

async function uploadSchematicFile(file) {
  if (!file) return;
  const lower = String(file.name || '').toLowerCase();
  if (!lower.endsWith('.litematic') && !lower.endsWith('.schem')) {
    return toast('仅支持 .litematic 或 .schem 投影文件', true);
  }
  const buf = await file.arrayBuffer();
  const bytes = new Uint8Array(buf);
  let bin = '';
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  try {
    toast(`正在解析 ${file.name}…`);
    const out = await api('/api/schematics/upload', {
      method: 'POST',
      body: JSON.stringify({ filename: file.name, content_b64: btoa(bin) }),
    });
    toast(out.message || '上传成功');
    await loadSchematics(true);
    if (out.blueprint?.id) selectBlueprint(out.blueprint.source, out.blueprint.id);
  } catch (e) {
    toast('上传失败：' + e.message, true);
  }
}

async function generateAiBlueprint() {
  const inp = document.getElementById('nl-arch-input');
  const desc = inp.value.trim();
  if (!desc) return toast('请先输入建筑描述', true);
  const btn = document.getElementById('btn-nl-gen');
  btn.disabled = true;
  btn.textContent = '生成中…';
  try {
    const out = await api('/api/schematics/generate', {
      method: 'POST',
      body: JSON.stringify({ description: desc }),
    });
    toast(out.message || '蓝图生成成功');
    inp.value = '';
    await loadSchematics(true);
    if (out.blueprint?.id) selectBlueprint(out.blueprint.source, out.blueprint.id);
  } catch (e) {
    toast('生成失败：' + e.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = '生成';
  }
}

async function parseBilibiliBlueprint() {
  const inp = document.getElementById('bili-url-input');
  const box = document.getElementById('bili-result');
  const diagBox = document.getElementById('bili-diag');
  const url = (inp?.value || '').trim();
  if (!url) return toast('请先粘贴 B 站视频链接或 BV 号', true);
  const btn = document.getElementById('btn-bili-parse');
  btn.disabled = true;
  btn.textContent = '解析中…';
  if (box) {
    box.classList.remove('hidden');
    box.textContent = '正在使用 WBI 签名抓取简介、置顶评论与字幕…';
  }
  if (diagBox) {
    diagBox.classList.add('hidden');
    diagBox.textContent = '';
  }
  try {
    const out = await api('/api/schematics/bilibili', {
      method: 'POST',
      body: JSON.stringify({ url, allow_ai_draft: true }),
    });
    if (diagBox && Array.isArray(out.diagnostics) && out.diagnostics.length) {
      diagBox.classList.remove('hidden');
      diagBox.textContent = '⚠ 抓取诊断：' + out.diagnostics.join('；');
    }
    if (out.channel === 'cloud_links' && Array.isArray(out.links)) {
      if (box) {
        box.replaceChildren();
        const tip = document.createElement('div');
        tip.textContent = out.message || '找到以下投影链接：';
        box.appendChild(tip);
        out.links.forEach((lk) => {
          const row = document.createElement('div');
          row.style.marginTop = '4px';
          const a = document.createElement('a');
          a.className = 'text-link';
          a.href = lk.url;
          a.target = '_blank';
          a.rel = 'noopener noreferrer';
          a.textContent = lk.host || lk.url;
          row.appendChild(a);
          if (lk.code) {
            const sp = document.createElement('span');
            sp.textContent = ` · 提取码: ${lk.code}`;
            row.appendChild(sp);
          }
          box.appendChild(row);
        });
      }
      toast('已提取 UP 主投影网盘链接！');
    } else if (out.blueprint?.id) {
      if (box) {
        box.textContent = (out.warning || out.message || '已导入蓝图！') + (out.cover_used ? '（已结合视频封面视觉参考）' : '');
      }
      toast(out.message || '解析成功！');
      await loadSchematics(true);
      selectBlueprint(out.blueprint.source, out.blueprint.id);
    } else if (box) {
      box.textContent = out.message || out.error || '未找到投影';
    }
  } catch (e) {
    if (box) box.textContent = '解析失败：' + e.message;
    toast('解析失败：' + e.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = '解析';
  }
}

async function saveBilibiliCookie() {
  const inp = document.getElementById('bili-cookie-input');
  const val = (inp?.value || '').trim();
  if (!val) return toast('请先粘贴 B 站 Cookie', true);
  try {
    await api('/api/config', { method: 'POST', body: JSON.stringify({ bilibili_cookie: val }) });
    if (inp) inp.value = '';
    toast('已加密保存 B 站 Cookie（界面仅显示脱敏状态）');
    await refreshState();
  } catch (e) {
    toast(e.message, true);
  }
}

async function clearBilibiliCookie() {
  try {
    await api('/api/config', { method: 'POST', body: JSON.stringify({ clear_bilibili_cookie: true }) });
    const inp = document.getElementById('bili-cookie-input');
    if (inp) inp.value = '';
    toast('已清除 B 站 Cookie');
    await refreshState();
  } catch (e) {
    toast(e.message, true);
  }
}

async function applyPreset(presetId) {
  try {
    const out = await api('/api/preset', { method: 'POST', body: JSON.stringify({ preset: presetId }) });
    toast(out.message || '已切换场景预设');
    formHydrated = false;
    await refreshState();
  } catch (e) {
    toast(e.message, true);
  }
}

function drawRadar(radar, inDeepDark, connected) {
  const canvas = document.getElementById('radar-canvas');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  const W = canvas.width;
  const H = canvas.height;
  const cx = W / 2;
  const cy = H / 2;
  const R = Math.min(cx, cy) - 10;
  const range = Number(radar?.range || 24);
  const scale = R / range;
  const tc = getThemeColors();
  const cs = getComputedStyle(document.documentElement);
  const accent = cs.getPropertyValue('--accent').trim() || '#34f5c5';
  const accent2 = cs.getPropertyValue('--accent-2').trim() || '#5ce1ff';
  const warn = '#f59e0b';
  const danger = '#fb7185';
  const villagerCol = '#a78bfa';

  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = tc.canvasBg;
  ctx.fillRect(0, 0, W, H);

  // Concentric range rings (8m / 16m / 24m)
  [1 / 3, 2 / 3, 1].forEach((frac) => {
    ctx.beginPath();
    ctx.arc(cx, cy, R * frac, 0, Math.PI * 2);
    ctx.strokeStyle = inDeepDark ? 'rgba(251,113,133,0.38)' : tc.grid;
    ctx.lineWidth = frac === 1 ? 1.4 : 1;
    ctx.stroke();
  });

  // Crosshairs
  ctx.strokeStyle = tc.grid;
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(cx - R, cy); ctx.lineTo(cx + R, cy);
  ctx.moveTo(cx, cy - R); ctx.lineTo(cx, cy + R);
  ctx.stroke();

  // Cardinal ticks
  ctx.fillStyle = tc.text;
  ctx.font = 'bold 9.5px "JetBrains Mono", Consolas, monospace';
  ctx.textAlign = 'center';
  ctx.fillText('N', cx, 11);
  ctx.fillText('S', cx, H - 3);
  ctx.fillText('W', 6, cy + 3);
  ctx.fillText('E', W - 6, cy + 3);

  const rangePill = document.getElementById('radar-range-pill');
  if (rangePill) {
    rangePill.textContent = inDeepDark ? '⚠ 深暗避险' : (connected ? `${range}m 实时` : '离线预览');
    rangePill.className = 'pill mono ' + (inDeepDark ? 'err' : (connected ? 'ok' : 'soft'));
  }

  if (!connected) {
    ctx.fillStyle = tc.text;
    ctx.globalAlpha = 0.72;
    ctx.font = '600 11px sans-serif';
    ctx.fillText('连接伙伴后显示实时态势', cx, cy + 28);
    ctx.globalAlpha = 1;
  }

  // Bot heading cone & center dot
  const yaw = Number(radar?.yaw || 0);
  const headingAngle = -yaw - Math.PI / 2;
  ctx.beginPath();
  ctx.moveTo(cx, cy);
  ctx.arc(cx, cy, R * 0.42, headingAngle - 0.36, headingAngle + 0.36);
  ctx.closePath();
  ctx.fillStyle = inDeepDark ? 'rgba(251,113,133,0.16)' : 'rgba(52,245,197,0.14)';
  ctx.fill();

  // Static points: chests & waypoints
  for (const pt of (radar?.points || [])) {
    const px = cx + Number(pt.dx || 0) * scale;
    const py = cy + Number(pt.dz || 0) * scale;
    if (Math.hypot(px - cx, py - cy) > R - 3) continue;
    if (pt.kind === 'chest') {
      ctx.fillStyle = warn;
      ctx.fillRect(px - 3, py - 3, 6, 6);
    } else {
      ctx.strokeStyle = accent2;
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.moveTo(px, py - 4); ctx.lineTo(px + 4, py); ctx.lineTo(px, py + 4); ctx.lineTo(px - 4, py);
      ctx.closePath();
      ctx.stroke();
    }
  }

  // Dynamic entities
  for (const ent of (radar?.entities || [])) {
    const ex = cx + Number(ent.dx || 0) * scale;
    const ey = cy + Number(ent.dz || 0) * scale;
    if (Math.hypot(ex - cx, ey - cy) > R - 3) continue;
    ctx.beginPath();
    if (ent.kind === 'warden') {
      ctx.arc(ex, ey, 6, 0, Math.PI * 2);
      ctx.fillStyle = '#ef4444';
      ctx.fill();
      ctx.strokeStyle = '#fecaca';
      ctx.lineWidth = 1.5;
      ctx.stroke();
    } else if (ent.kind === 'owner') {
      ctx.arc(ex, ey, 4.5, 0, Math.PI * 2);
      ctx.fillStyle = accent2;
      ctx.fill();
    } else if (ent.kind === 'hostile') {
      ctx.arc(ex, ey, 3.6, 0, Math.PI * 2);
      ctx.fillStyle = danger;
      ctx.fill();
    } else if (ent.kind === 'villager') {
      ctx.arc(ex, ey, 3.6, 0, Math.PI * 2);
      ctx.fillStyle = villagerCol;
      ctx.fill();
    } else if (ent.kind === 'player') {
      ctx.arc(ex, ey, 3.8, 0, Math.PI * 2);
      ctx.fillStyle = '#38bdf8';
      ctx.fill();
    } else {
      ctx.arc(ex, ey, 2.2, 0, Math.PI * 2);
      ctx.fillStyle = tc.text;
      ctx.globalAlpha = 0.65;
      ctx.fill();
      ctx.globalAlpha = 1;
    }
  }

  // Center marker (Xiaoyi)
  ctx.beginPath();
  ctx.arc(cx, cy, 4, 0, Math.PI * 2);
  ctx.fillStyle = accent;
  ctx.fill();
}

async function startBuildCurrent() {
  if (!currentBp) return toast('请先选择要建造的蓝图', true);
  const anchor = document.getElementById('bld-anchor').value;
  const mode = document.getElementById('bld-mode').value;
  const consumeMaterials = document.getElementById('bld-consume').checked;
  const delayMs = Number(document.getElementById('bld-speed').value || 120);
  const origin = {
    x: Number(document.getElementById('bld-x').value || 0),
    y: Number(document.getElementById('bld-y').value || 64),
    z: Number(document.getElementById('bld-z').value || 0),
  };
  try {
    const out = await api('/api/build/start', {
      method: 'POST',
      body: JSON.stringify({
        source: currentBp.source,
        id: currentBp.id,
        rotation: currentBp.rotation,
        anchor,
        origin,
        mode,
        consumeMaterials,
        delayMs,
      }),
    });
    toast(out.message || '已下发建造任务');
    await refreshState();
  } catch (e) {
    toast(e.message, true);
  }
}

async function buildCmd(cmd) {
  try {
    const out = await api(`/api/build/${cmd}`, { method: 'POST', body: '{}' });
    toast(out.message || '已执行');
    await refreshState();
  } catch (e) {
    toast(e.message, true);
  }
}

async function resumeBuildCheckpoint() {
  try {
    const out = await api('/api/build/resume_checkpoint', { method: 'POST', body: '{}' });
    toast(out.message || '已从断点恢复建造');
    await refreshState();
  } catch (e) {
    toast(e.message, true);
  }
}

// ==================== Actions & v4.0 Endpoints ====================

async function refreshState() {
  try {
    const s = await api('/api/state');
    renderState(s);
  } catch {
    // quiet retry
  }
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

function triggerEmote(target, pose) {
  setStagePose(pose || 'cheer', 2800);
  botAction({ action: 'emote', target });
}

function runWorkflow(planId, label) {
  toast(`已启动流程：${label}`);
  botAction({ action: 'plan', target: planId });
}

async function addMemoryNote() {
  const inp = document.getElementById('mem-text');
  const tag = document.getElementById('mem-tag').value || '备注';
  const text = inp.value.trim();
  if (!text) return toast('请输入要记住的内容', true);
  try {
    await api('/api/memory', { method: 'POST', body: JSON.stringify({ op: 'add', text, tag }) });
    inp.value = '';
    toast('已写入长期记忆');
    await refreshState();
  } catch (e) {
    toast(e.message, true);
  }
}

async function deleteMemoryNote(id) {
  try {
    await api('/api/memory', { method: 'POST', body: JSON.stringify({ op: 'delete', id }) });
    toast('已删除记忆便签');
    await refreshState();
  } catch (e) {
    toast(e.message, true);
  }
}

async function addWaypoint() {
  const name = document.getElementById('wp-name').value.trim();
  const x = Number(document.getElementById('wp-x').value);
  const y = Number(document.getElementById('wp-y').value);
  const z = Number(document.getElementById('wp-z').value);
  const dimension = document.getElementById('wp-dim').value || 'overworld';
  if (!name) return toast('请填写传送点名称', true);
  try {
    await api('/api/waypoints', { method: 'POST', body: JSON.stringify({ op: 'set', name, x, y, z, dimension }) });
    document.getElementById('wp-name').value = '';
    document.getElementById('wp-add-form').classList.add('hidden');
    toast(`已保存传送点「${name}」`);
    await refreshState();
  } catch (e) {
    toast(e.message, true);
  }
}

async function goWaypoint(name) {
  try {
    const out = await api('/api/waypoints', { method: 'POST', body: JSON.stringify({ op: 'go', name }) });
    toast(out.message || `正在前往「${name}」`);
    await refreshState();
  } catch {
    botAction({ action: 'goto_waypoint', target: name });
  }
}

async function deleteWaypoint(name) {
  try {
    await api('/api/waypoints', { method: 'POST', body: JSON.stringify({ op: 'delete', name }) });
    toast(`已删除「${name}」`);
    await refreshState();
  } catch (e) {
    toast(e.message, true);
  }
}

async function setCompanionMode(mode) {
  try {
    await api('/api/config', { method: 'POST', body: JSON.stringify({ companion_mode: mode }) });
    await botAction({ action: 'set_mode', target: mode });
    toast(`已切换陪伴模式：${MODE_LABELS[mode] || mode}`);
  } catch (e) {
    toast(e.message, true);
  }
}

async function setVoiceSfxMode(mode) {
  try {
    await api('/api/config', { method: 'POST', body: JSON.stringify({ voice_sfx_mode: mode }) });
    const lbl = { edge_tts: 'Edge-TTS 语音', animalese: '森语气泡音效', silent: '纯字幕静音' }[mode] || mode;
    toast(`已切换播报模式：${lbl}`);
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

async function setQuotaSaverMode(mode) {
  try {
    await api('/api/config', { method: 'POST', body: JSON.stringify({ quota_saver_mode: mode }) });
    toast('已切换 AGY 额度省流策略');
    await refreshState();
  } catch (e) {
    toast(e.message, true);
  }
}

function applyDetectedLanPort() {
  if (!stateCache?.detected_lan_port) return;
  document.getElementById('cfg-bot-port').value = String(stateCache.detected_lan_port);
  saveBotConfig();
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
    toast('大脑与声线配置已保存');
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
    const s = await api('/api/state');
    stateCache = s;
    if (s.config) renderFallbackList(s.config);
  } catch (e) {
    toast(e.message, true);
  }
}

async function testFallback(key) {
  const row = document.querySelector(`.fb-row[data-fb="${CSS.escape(key)}"]`);
  if (!row) return;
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
    survival_reflexes: document.getElementById('cfg-survival-reflexes').checked,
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
    toast('联机与守护开关已保存');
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

// ==================== Delegated Event Binding (XSS-safe!) ====================

function initDelegatedEvents() {
  document.addEventListener('click', (e) => {
    const bpBtn = e.target.closest('[data-bp-id][data-bp-source]');
    if (bpBtn) {
      selectBlueprint(bpBtn.dataset.bpSource, bpBtn.dataset.bpId);
      return;
    }
    const fbBtn = e.target.closest('[data-fb-test]');
    if (fbBtn) {
      testFallback(fbBtn.dataset.fbTest);
      return;
    }
    const wpDel = e.target.closest('[data-wp-del]');
    if (wpDel) {
      e.stopPropagation();
      deleteWaypoint(wpDel.dataset.wpDel);
      return;
    }
    const wpGo = e.target.closest('[data-wp-go]');
    if (wpGo) {
      goWaypoint(wpGo.dataset.wpGo);
      return;
    }
    const memDel = e.target.closest('[data-mem-del]');
    if (memDel) {
      deleteMemoryNote(memDel.dataset.memDel);
      return;
    }
    const craftBtn = e.target.closest('[data-craft-id]');
    if (craftBtn) {
      botAction({ action: 'recursive_craft', target: craftBtn.dataset.craftId, count: 1 });
    }
  });
}

// ==================== Boot ====================

(async () => {
  const params = new URLSearchParams(location.search);
  const qTheme = params.get('theme');
  let initialTheme = 'mint';
  if (VALID_THEMES.has(qTheme)) {
    initialTheme = qTheme;
  } else {
    try {
      const saved = localStorage.getItem('mc_agy_theme');
      if (VALID_THEMES.has(saved)) initialTheme = saved;
    } catch {}
  }
  setTheme(initialTheme, false);

  initDelegatedEvents();
  initStageDrag();
  initLayerHoverAndDrop();
  render3DSkin('mint_3d');

  const reqTab = params.get('tab');
  if (reqTab) switchTab(reqTab);

  try {
    itemsZh = await api('/api/items_zh');
  } catch {}
  await refreshState();
  setInterval(refreshState, 1800);
})();
