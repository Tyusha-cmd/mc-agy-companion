/* =====================================================================
   晓伊 · Atelier Companion v6.0 Client
   Zero-CDN · WebGL skinview3d · Real MC 26.2 Pixel Icons · Live 3D POV
   ===================================================================== */

let stateCache = null;
let itemsZh = {};
let stageStudioMode = false;
let currentSkinUrl = '';
let currentSkinVariant = 'mint_3d';
let formHydrated = false;
let fbResults = {};
let currentInvTab = 'backpack';
let currentDeckTab = 'inv';
let currentOpsTab = 'conn';
let currentActiveTab = 'overview';
let currentLogFilter = 'ALL';
let cachedLogLines = [];
let lastChatSig = '';
let lastTaskSig = '';
let lastWpSig = '';
let lastMemSig = '';
let lastChestSig = '';
let lastCraftSig = '';
let lastDiagSig = '';
let lastLoopSig = '';
let schCatalogLoaded = false;
let currentBp = null;
let currentMatDiff = {};
let layerMeta = null;
let hoverCell = null;
let layerTimer = null;

// WebGL skinview3d instance + CSS3D fallback state
let skinViewer = null;
let useWebglSkin = false;
let animRafId = null;
let povTimer = null;
let povMode = 'iso';
let povPaused = false;
let lastPovSnap = null;

const VALID_THEMES = new Set(['slate', 'sakura', 'nebula', 'mint']);
const VALID_TABS = new Set(['overview', 'pov', 'builder', 'brain', 'bot', 'logs']);

const MODE_LABELS = {
  follow: '陪玩跟随',
  base_keeper: '基地管家',
  miner: '矿洞搭子',
  builder: '建筑助手',
  guard: '护卫模式',
};

const POSE_LABELS = {
  idle: '待机呼吸',
  walk: '轻松散步',
  wave: '开心招手',
  run: '元气疾跑',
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
  rx: -8, ry: -22, dragging: false, lastX: 0, lastY: 0,
  autoSpin: false, pose: 'idle', poseRevertTimer: null, parts: null, t: 0, lastTs: 0,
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
    headers: { 'Content-Type': 'application/json', ...(opts.headers || {}) },
    ...opts,
  });
  let data = null;
  try { data = await res.json(); } catch {}
  if (!res.ok) {
    throw new Error((data && (data.error || data.message)) || `HTTP ${res.status}`);
  }
  return data;
}

function stripMcNs(name) {
  const s = String(name || '').trim().toLowerCase();
  return s.startsWith('minecraft:') ? s.slice(10) : s;
}

function zhItemName(rawName, fallback) {
  const key = stripMcNs(rawName);
  return itemsZh[key] || fallback || key || '物品';
}

function classifyItem(rawName) {
  const n = stripMcNs(rawName);
  if (/(diamond|emerald|iron_ingot|gold_ingot|copper_ingot|ore|lapis|coal|netherite|quartz)/.test(n)) return 'cat-ores';
  if (/(sword|pickaxe|axe|shovel|hoe|helmet|chestplate|leggings|boots|shield|bow|trident|mace|elytra|totem)/.test(n)) return 'cat-gear';
  if (/(bread|apple|carrot|potato|beef|porkchop|mutton|chicken|salmon|cod|stew|melon|berries|wheat|seed)/.test(n)) return 'cat-food';
  return '';
}

function mcIconHtml(rawName, count = null, cls = 'mc-px-icon') {
  const key = stripMcNs(rawName);
  const safeKey = /^[a-z0-9_]{1,64}$/.test(key) ? key : '';
  const zh = zhItemName(key, key);
  const shortFallback = zh.slice(0, 4);
  if (!safeKey) {
    return `<span class="inv-fallback-txt">${esc(shortFallback)}</span>`;
  }
  const qtyHtml = (count !== null && count > 1) ? `<span class="inv-qty mono">${esc(count)}</span>` : '';
  if (safeKey === 'shield') {
    return `<span class="mc-svg-icon" title="${esc(zh)}">${svgIcon('i-shield', 'ic')}</span>${qtyHtml}`;
  }
  return `<img class="${esc(cls)}" src="/api/mc-icon/${esc(safeKey)}.png" alt="${esc(zh)}" data-fallback="${esc(shortFallback)}" loading="lazy" />${qtyHtml}`;
}

function getBlockHexColor(rawName) {
  const n = stripMcNs(rawName);
  if (!n || n === 'air') return null;
  if (n.includes('water')) return '#2b6cb0';
  if (n.includes('lava') || n.includes('fire')) return '#dd6b20';
  if (n.includes('grass_block')) return '#5f9e48';
  if (n.includes('leaves')) return n.includes('cherry') ? '#f3a6c8' : '#3d7a36';
  if (n.includes('cherry')) return '#e294b4';
  if (n.includes('sculk') || n.includes('warden')) return '#0f4c5c';
  if (n.includes('obsidian')) return '#2b1e3e';
  if (n.includes('deepslate')) return '#4b5262';
  if (n.includes('stone') || n.includes('cobble') || n.includes('andesite')) return '#828b99';
  if (n.includes('dirt') || n.includes('mud')) return '#7c5333';
  if (n.includes('sand')) return '#dfd09c';
  if (n.includes('log') || n.includes('wood') || n.includes('planks') || n.includes('chest') || n.includes('barrel')) return '#9e7040';
  if (n.includes('iron') || n.includes('anvil')) return '#c8cdd4';
  if (n.includes('gold')) return '#f0c419';
  if (n.includes('diamond')) return '#38bdf8';
  if (n.includes('redstone') || n.includes('tnt')) return '#dc2626';
  if (n.includes('emerald')) return '#10b981';
  if (n.includes('torch') || n.includes('lantern') || n.includes('glow')) return '#fde047';
  if (n.includes('glass') || n.includes('ice')) return '#93c5fd';
  if (n.includes('wool') || n.includes('bed')) return '#e2e8f0';
  if (n.includes('craft') || n.includes('furnace') || n.includes('enchant')) return '#6366f1';
  return '#7b8794';
}

function shadeHex(hex, factor) {
  const num = parseInt(hex.slice(1), 16);
  const r = Math.min(255, Math.max(0, Math.round(((num >> 16) & 255) * factor)));
  const g = Math.min(255, Math.max(0, Math.round(((num >> 8) & 255) * factor)));
  const b = Math.min(255, Math.max(0, Math.round((num & 255) * factor)));
  return `rgb(${r},${g},${b})`;
}

// ==================== Theme & Navigation ====================

function setTheme(theme, persist = true) {
  const normalized = theme === 'mint' ? 'slate' : (VALID_THEMES.has(theme) ? theme : 'slate');
  document.documentElement.setAttribute('data-theme', normalized);
  document.querySelectorAll('.theme-btn').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.themeSet === normalized);
  });
  if (persist) {
    try { localStorage.setItem('mc_agy_theme', normalized); } catch {}
    api('/api/config', { method: 'POST', body: JSON.stringify({ panel_theme: normalized }) }).catch(() => {});
  }
  if (stateCache?.bot?.radar) {
    drawRadar(stateCache.bot.radar, Boolean(stateCache.bot.inDeepDark), Boolean(stateCache.bot.connected));
  }
}

function switchTab(name) {
  if (name === 'logs') {
    switchTab('bot');
    switchOpsTab('logs');
    return;
  }
  const target = VALID_TABS.has(name) ? name : 'overview';
  currentActiveTab = target;
  document.querySelectorAll('.tab-btn').forEach((b) => b.classList.toggle('active', b.dataset.tab === target));
  document.querySelectorAll('.tab-pane').forEach((p) => p.classList.toggle('active', p.id === `tab-${target}`));

  if (target === 'builder') loadSchematics(false);
  if (target === 'pov') {
    startPovPolling();
  } else {
    stopPovPolling();
  }
  if (target === 'bot' && currentOpsTab === 'logs') loadLogs();
}

function switchDeckTab(deck) {
  currentDeckTab = deck;
  document.querySelectorAll('.deck-tab').forEach((b) => b.classList.toggle('active', b.dataset.deck === deck));
  document.querySelectorAll('.deck-pane').forEach((p) => p.classList.toggle('active', p.id === `deck-${deck}`));
  if (deck === 'radar' && stateCache?.bot) {
    drawRadar(stateCache.bot.radar, Boolean(stateCache.bot.inDeepDark), Boolean(stateCache.bot.connected));
  }
}

function switchInvTab(tab) {
  currentInvTab = tab;
  document.querySelectorAll('.inv-tab').forEach((b) => b.classList.toggle('active', b.dataset.invtab === tab));
  document.getElementById('inv-pane-backpack').classList.toggle('hidden', tab !== 'backpack');
  document.getElementById('inv-pane-chests').classList.toggle('hidden', tab !== 'chests');
  document.getElementById('inv-pane-craft').classList.toggle('hidden', tab !== 'craft');
}

function switchOpsTab(ops) {
  currentOpsTab = ops;
  document.querySelectorAll('.subtab-btn').forEach((b) => b.classList.toggle('active', b.dataset.ops === ops));
  document.querySelectorAll('.ops-pane').forEach((p) => p.classList.toggle('active', p.id === `ops-${ops}`));
  if (ops === 'logs') loadLogs();
}

function toggleWpForm() {
  document.getElementById('wp-add-form').classList.toggle('hidden');
}

// ==================== WebGL skinview3d + CSS3D Fallback ====================

function skinUrlForVariant(variant) {
  return variant === 'starry_3d' ? '/api/assets/xiaoyi_starry_slim.png' : '/api/assets/xiaoyi_slim.png';
}

function previewUrlForVariant(variant) {
  return variant === 'starry_3d' ? '/api/assets/xiaoyi_starry_preview.png' : '/api/assets/xiaoyi_preview.png';
}

function applySkinViewerAnimation(pose) {
  if (!skinViewer || !window.skinview3d) return;
  const S = window.skinview3d;
  try {
    if (pose === 'walk' && S.WalkingAnimation) {
      skinViewer.animation = new S.WalkingAnimation();
      skinViewer.animation.speed = 0.85;
    } else if (pose === 'run' && S.RunningAnimation) {
      skinViewer.animation = new S.RunningAnimation();
      skinViewer.animation.speed = 0.9;
    } else if (pose === 'wave' && S.WaveAnimation) {
      skinViewer.animation = new S.WaveAnimation();
    } else if (pose === 'mine' && S.WalkingAnimation) {
      skinViewer.animation = new S.WalkingAnimation();
      skinViewer.animation.speed = 1.65;
    } else if (S.IdleAnimation) {
      skinViewer.animation = new S.IdleAnimation();
    }
  } catch {}
}

function initWebglSkinViewer(variant) {
  const canvas = document.getElementById('skin3d-canvas');
  const cssStage = document.getElementById('mc-stage');
  const pill = document.getElementById('stage-engine-pill');
  if (!canvas || !window.skinview3d || typeof window.skinview3d.SkinViewer !== 'function') {
    return false;
  }
  try {
    if (!skinViewer) {
      skinViewer = new window.skinview3d.SkinViewer({
        canvas,
        width: 268,
        height: 194,
        skin: skinUrlForVariant(variant),
        model: variant === 'vanilla_2d' ? 'default' : 'slim',
      });
      skinViewer.fov = 38;
      skinViewer.zoom = 0.78;
      skinViewer.autoRotate = rigState.autoSpin;
      skinViewer.autoRotateSpeed = 0.35;
      skinViewer.controls.enableZoom = false;
      skinViewer.controls.enablePan = false;
      // Frame front 3/4 hero view with full head-to-feet breathing margin
      if (skinViewer.camera?.position) {
        skinViewer.camera.position.set(-14, 6, 46);
        skinViewer.camera.lookAt(0, 0, 0);
      }
      if (skinViewer.globalLight) skinViewer.globalLight.intensity = 2.6;
      if (skinViewer.cameraLight) skinViewer.cameraLight.intensity = 0.9;
      applySkinViewerAnimation(rigState.pose);
    } else {
      skinViewer.loadSkin(skinUrlForVariant(variant), {
        model: variant === 'vanilla_2d' ? 'default' : 'slim',
      });
    }
    canvas.classList.remove('hidden');
    cssStage.classList.add('hidden');
    if (pill) pill.textContent = 'WebGL 3D';
    useWebglSkin = true;
    return true;
  } catch {
    useWebglSkin = false;
    canvas.classList.add('hidden');
    cssStage.classList.remove('hidden');
    if (pill) pill.textContent = 'CSS 3D';
    return false;
  }
}

// Minimal CSS3D fallback (only used if WebGL context cannot be created)
function sliceUV(img, sx, sy, sw, sh) {
  const c = document.createElement('canvas');
  c.width = sw; c.height = sh;
  const ctx = c.getContext('2d');
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(img, sx, sy, sw, sh, 0, 0, sw, sh);
  return c.toDataURL();
}

function makeFallbackCube(img, w, h, d, tx, ty, cx, cy, cz, px = 4.6) {
  const box = document.createElement('div');
  box.className = 'mc-cube';
  const W = w * px, H = h * px, D = d * px;
  box.style.width = `${W}px`; box.style.height = `${H}px`;
  box.style.left = `${cx * px - W / 2}px`; box.style.top = `${cy * px - H / 2}px`;
  box.style.transform = `translateZ(${cz * px}px)`;
  const faces = [
    [W, H, `translateZ(${D / 2}px)`, tx + d, ty + d, w, h],
    [W, H, `rotateY(180deg) translateZ(${D / 2}px)`, tx + d + w + d, ty + d, w, h],
    [D, H, `rotateY(90deg) translateZ(${W / 2}px)`, tx + d + w, ty + d, d, h],
    [D, H, `rotateY(-90deg) translateZ(${W / 2}px)`, tx, ty + d, d, h],
    [W, D, `rotateX(90deg) translateZ(${H / 2}px)`, tx + d, ty, w, d],
    [W, D, `rotateX(-90deg) translateZ(${H / 2}px)`, tx + d + w, ty, w, d],
  ];
  for (const [fw, fh, tf, sx, sy, sw, sh] of faces) {
    const f = document.createElement('div');
    f.className = 'mc-face';
    f.style.width = `${fw}px`; f.style.height = `${fh}px`;
    f.style.left = `${(W - fw) / 2}px`; f.style.top = `${(H - fh) / 2}px`;
    f.style.backgroundImage = `url(${sliceUV(img, sx, sy, sw, sh)})`;
    f.style.backgroundSize = '100% 100%';
    f.style.transform = tf;
    box.appendChild(f);
  }
  return box;
}

function renderFallbackCss3D(variant) {
  const rig = document.getElementById('mc-rig');
  if (!rig) return;
  const img = new Image();
  img.crossOrigin = 'anonymous';
  img.onload = () => {
    rig.replaceChildren();
    rig.appendChild(makeFallbackCube(img, 8, 8, 8, 0, 0, 0, -10, 0));
    rig.appendChild(makeFallbackCube(img, 8, 12, 4, 16, 16, 0, 0, 0));
    rig.appendChild(makeFallbackCube(img, 3, 12, 4, 40, 16, -5.5, 0, 0));
    rig.appendChild(makeFallbackCube(img, 3, 12, 4, 32, 48, 5.5, 0, 0));
    rig.appendChild(makeFallbackCube(img, 4, 12, 4, 0, 16, -2, 12, 0));
    rig.appendChild(makeFallbackCube(img, 4, 12, 4, 16, 48, 2, 12, 0));
    rig.style.transform = `rotateX(${rigState.rx}deg) rotateY(${rigState.ry}deg)`;
  };
  img.src = skinUrlForVariant(variant);
}

function render3DSkin(variant) {
  currentSkinVariant = variant || 'mint_3d';
  const skinUrl = skinUrlForVariant(currentSkinVariant);
  document.getElementById('studio-img').src = previewUrlForVariant(currentSkinVariant);
  document.querySelectorAll('.skin-switch-row .seg-btn').forEach((b) => {
    b.classList.toggle('active', b.dataset.skin === currentSkinVariant);
  });
  const lbl = document.getElementById('stage-variant-label');
  if (lbl) lbl.textContent = currentSkinVariant === 'starry_3d' ? '3D 星空裙' : (currentSkinVariant === 'vanilla_2d' ? '原版 2D' : '3D 薄荷少女');

  if (skinUrl === currentSkinUrl && (useWebglSkin || rigState.parts)) return;
  currentSkinUrl = skinUrl;
  if (!initWebglSkinViewer(currentSkinVariant)) {
    renderFallbackCss3D(currentSkinVariant);
  }
}

function setStagePose(pose, autoRevertMs = 0) {
  rigState.pose = pose;
  document.querySelectorAll('.pose-btn').forEach((b) => b.classList.toggle('active', b.dataset.pose === pose));
  const pill = document.getElementById('stage-mood-pill');
  if (pill) pill.textContent = POSE_LABELS[pose] || '待机呼吸';
  if (useWebglSkin) applySkinViewerAnimation(pose);
  clearTimeout(rigState.poseRevertTimer);
  if (autoRevertMs > 0) {
    rigState.poseRevertTimer = setTimeout(() => setStagePose('idle'), autoRevertMs);
  }
}

function toggleAutoSpin() {
  rigState.autoSpin = !rigState.autoSpin;
  document.getElementById('btn-autospin')?.classList.toggle('active', rigState.autoSpin);
  if (skinViewer) skinViewer.autoRotate = rigState.autoSpin;
}

function toggleStageMode() {
  stageStudioMode = !stageStudioMode;
  document.getElementById('skin3d-canvas')?.classList.toggle('hidden', stageStudioMode || !useWebglSkin);
  document.getElementById('mc-stage')?.classList.toggle('hidden', stageStudioMode || useWebglSkin);
  document.getElementById('studio-img')?.classList.toggle('hidden', !stageStudioMode);
  document.getElementById('btn-stage-mode').textContent = stageStudioMode ? '3D 舞台' : '四视图';
}

function initStageDrag() {
  const vp = document.getElementById('stage-viewport');
  if (!vp) return;
  vp.addEventListener('pointerdown', (e) => {
    if (useWebglSkin || stageStudioMode) return;
    rigState.dragging = true;
    rigState.lastX = e.clientX;
    rigState.lastY = e.clientY;
  });
  window.addEventListener('pointermove', (e) => {
    if (!rigState.dragging || useWebglSkin) return;
    rigState.ry += (e.clientX - rigState.lastX) * 0.65;
    rigState.rx = Math.max(-45, Math.min(35, rigState.rx - (e.clientY - rigState.lastY) * 0.45));
    rigState.lastX = e.clientX; rigState.lastY = e.clientY;
    const rig = document.getElementById('mc-rig');
    if (rig) rig.style.transform = `rotateX(${rigState.rx}deg) rotateY(${rigState.ry}deg)`;
  });
  window.addEventListener('pointerup', () => { rigState.dragging = false; });

  if (!animRafId) {
    const loop = () => {
      if (!useWebglSkin && rigState.autoSpin && !rigState.dragging && !stageStudioMode) {
        rigState.ry += 0.35;
        const rig = document.getElementById('mc-rig');
        if (rig) rig.style.transform = `rotateX(${rigState.rx}deg) rotateY(${rigState.ry}deg)`;
      }
      animRafId = requestAnimationFrame(loop);
    };
    animRafId = requestAnimationFrame(loop);
  }
}

// ==================== Live 3D Voxel POV Renderer ====================

function setPovMode(mode) {
  povMode = mode === 'fp' ? 'fp' : 'iso';
  document.querySelectorAll('[data-povmode]').forEach((b) => b.classList.toggle('active', b.dataset.povmode === povMode));
  if (lastPovSnap) renderPovCanvas(lastPovSnap);
}

function togglePovPause() {
  povPaused = !povPaused;
  document.getElementById('btn-pov-pause').textContent = povPaused ? '恢复画面' : '暂停画面';
}

function startPovPolling() {
  stopPovPolling();
  pollPovOnce();
  povTimer = setInterval(pollPovOnce, 700);
}

function stopPovPolling() {
  if (povTimer) { clearInterval(povTimer); povTimer = null; }
}

async function pollPovOnce() {
  if (povPaused || currentActiveTab !== 'pov') return;
  try {
    const out = await api('/api/bot/pov');
    const emptyEl = document.getElementById('pov-empty');
    const pill = document.getElementById('pov-stats-pill');
    if (!out || !out.ok || !out.pov) {
      emptyEl?.classList.remove('hidden');
      if (pill) pill.textContent = out?.connected ? '等待帧' : '离线';
      return;
    }
    emptyEl?.classList.add('hidden');
    lastPovSnap = out.pov;
    if (pill) pill.textContent = `${(out.pov.blocks || []).length} 方块 · ${(out.pov.entities || []).length} 实体`;
    renderPovCanvas(out.pov);
  } catch {}
}

function renderPovCanvas(pov) {
  const canvas = document.getElementById('pov-canvas');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  const W = canvas.width, H = canvas.height;

  // Sky / dimension gradient
  const dim = String(pov.dimension || 'overworld');
  const isNether = dim.includes('nether');
  const isEnd = dim.includes('end');
  const sky = ctx.createLinearGradient(0, 0, 0, H);
  if (isNether) { sky.addColorStop(0, '#2a0f12'); sky.addColorStop(1, '#4a1b18'); }
  else if (isEnd) { sky.addColorStop(0, '#0c0b18'); sky.addColorStop(1, '#1e1930'); }
  else if (pov.inDeepDark) { sky.addColorStop(0, '#040b12'); sky.addColorStop(1, '#09222c'); }
  else {
    const tod = Number(pov.timeOfDay ?? 6000);
    const night = tod >= 12541 && tod <= 23458;
    sky.addColorStop(0, night ? '#0c1224' : '#1b3554');
    sky.addColorStop(1, night ? '#1b2640' : '#2f5878');
  }
  ctx.fillStyle = sky;
  ctx.fillRect(0, 0, W, H);

  const blocks = Array.isArray(pov.blocks) ? pov.blocks : [];
  const entities = Array.isArray(pov.entities) ? pov.entities : [];

  if (povMode === 'iso') {
    const tileW = 34, tileH = 17, blockH = 21;
    const cx = W / 2, cy = H * 0.56;
    const list = blocks.map((b) => ({ dx: b[0], dy: b[1], dz: b[2], name: b[3], depth: b[0] + b[2] + b[1] * 0.01 }));
    list.sort((a, b) => a.depth - b.depth || a.dy - b.dy);

    for (const blk of list) {
      const col = getBlockHexColor(blk.name);
      if (!col) continue;
      const sx = cx + (blk.dx - blk.dz) * (tileW / 2);
      const sy = cy + (blk.dx + blk.dz) * (tileH / 2) - blk.dy * blockH;
      // Top
      ctx.fillStyle = shadeHex(col, 1.12);
      ctx.beginPath();
      ctx.moveTo(sx, sy - tileH / 2);
      ctx.lineTo(sx + tileW / 2, sy);
      ctx.lineTo(sx, sy + tileH / 2);
      ctx.lineTo(sx - tileW / 2, sy);
      ctx.closePath(); ctx.fill();
      // Left face
      ctx.fillStyle = shadeHex(col, 0.78);
      ctx.beginPath();
      ctx.moveTo(sx - tileW / 2, sy);
      ctx.lineTo(sx, sy + tileH / 2);
      ctx.lineTo(sx, sy + tileH / 2 + blockH);
      ctx.lineTo(sx - tileW / 2, sy + blockH);
      ctx.closePath(); ctx.fill();
      // Right face
      ctx.fillStyle = shadeHex(col, 0.60);
      ctx.beginPath();
      ctx.moveTo(sx + tileW / 2, sy);
      ctx.lineTo(sx, sy + tileH / 2);
      ctx.lineTo(sx, sy + tileH / 2 + blockH);
      ctx.lineTo(sx + tileW / 2, sy + blockH);
      ctx.closePath(); ctx.fill();
    }

    // Draw bot marker at origin
    ctx.fillStyle = '#1bd96a';
    ctx.beginPath(); ctx.arc(cx, cy - 12, 8, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = '#ffffff'; ctx.lineWidth = 2; ctx.stroke();

    // Entities with crisp translucent pill backing for labels
    for (const e of entities) {
      const sx = cx + (e.dx - e.dz) * (tileW / 2);
      const sy = cy + (e.dx + e.dz) * (tileH / 2) - e.dy * blockH - 12;
      const eCol = e.kind === 'owner' ? '#38bdf8' : e.kind === 'hostile' ? '#f87171' : e.kind === 'warden' ? '#c084fc' : e.kind === 'villager' ? '#34d399' : '#fbbf24';
      ctx.fillStyle = eCol;
      ctx.beginPath(); ctx.arc(sx, sy, 5.5, 0, Math.PI * 2); ctx.fill();
      ctx.strokeStyle = 'rgba(10,13,20,0.75)'; ctx.lineWidth = 1.5; ctx.stroke();
      const lbl = String(e.name || e.kind).slice(0, 10);
      ctx.font = 'bold 11px "Segoe UI", sans-serif';
      const tw = ctx.measureText(lbl).width + 10;
      ctx.fillStyle = 'rgba(10,13,20,0.72)';
      ctx.fillRect(sx - tw / 2, sy - 24, tw, 15);
      ctx.textAlign = 'center';
      ctx.fillStyle = '#f8fafc';
      ctx.fillText(lbl, sx, sy - 13);
    }
  } else {
    // First-person perspective projection using bot yaw/pitch
    const yaw = Number(pov.yaw || 0);
    const cosY = Math.cos(yaw), sinY = Math.sin(yaw);
    const fov = 420;
    const cx = W / 2, cy = H / 2 + 24;
    const proj = (dx, dy, dz) => {
      const rx = dx * cosY - dz * sinY;
      const rz = -dx * sinY - dz * cosY; // MC yaw=0 faces -Z
      if (rz <= 0.35) return null;
      const scale = fov / rz;
      return { x: cx + rx * scale, y: cy - (dy - 1.45) * scale, z: rz, s: scale };
    };
    const items = [];
    for (const b of blocks) {
      const p = proj(b[0], b[1], b[2]);
      if (!p) continue;
      items.push({ kind: 'blk', ...p, name: b[3] });
    }
    for (const e of entities) {
      const p = proj(e.dx, e.dy + 0.9, e.dz);
      if (!p) continue;
      items.push({ kind: 'ent', ...p, ent: e });
    }
    items.sort((a, b) => b.z - a.z);
    for (const it of items) {
      if (it.kind === 'blk') {
        const col = getBlockHexColor(it.name);
        if (!col) continue;
        const sz = Math.min(180, Math.max(4, it.s * 0.98));
        const fog = Math.max(0.35, Math.min(1.05, 1.08 - it.z * 0.055));
        ctx.fillStyle = shadeHex(col, fog);
        ctx.fillRect(it.x - sz / 2, it.y - sz / 2, sz, sz);
        ctx.strokeStyle = 'rgba(0,0,0,0.18)';
        ctx.strokeRect(it.x - sz / 2, it.y - sz / 2, sz, sz);
      } else {
        const e = it.ent;
        const sz = Math.min(80, Math.max(8, it.s * 0.55));
        const eCol = e.kind === 'owner' ? '#38bdf8' : e.kind === 'hostile' ? '#f87171' : e.kind === 'warden' ? '#c084fc' : e.kind === 'villager' ? '#34d399' : '#fbbf24';
        ctx.fillStyle = eCol;
        ctx.beginPath(); ctx.arc(it.x, it.y, sz / 2, 0, Math.PI * 2); ctx.fill();
        ctx.font = 'bold 12px "Segoe UI", sans-serif';
        ctx.textAlign = 'center'; ctx.fillStyle = '#fff';
        ctx.fillText(`${e.name} ${e.dist}m`, it.x, it.y - sz / 2 - 5);
      }
    }
    // Crosshair
    ctx.strokeStyle = 'rgba(255,255,255,0.55)';
    ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.moveTo(W / 2 - 8, H / 2); ctx.lineTo(W / 2 + 8, H / 2); ctx.moveTo(W / 2, H / 2 - 8); ctx.lineTo(W / 2, H / 2 + 8); ctx.stroke();
  }

  // Subtle corner HUD overlay
  ctx.fillStyle = 'rgba(0,0,0,0.45)';
  ctx.fillRect(14, 14, 210, 44);
  ctx.fillStyle = '#f8fafc';
  ctx.font = '12px Consolas, monospace';
  ctx.textAlign = 'left';
  ctx.fillText(`POS ${pov.pos?.x ?? 0}, ${pov.pos?.y ?? 0}, ${pov.pos?.z ?? 0}`, 22, 33);
  ctx.fillText(`HP ${pov.health ?? 20}/20  FOOD ${pov.food ?? 20}/20`, 22, 50);
}

// ==================== Form Hydration ====================

function hydrateForms(cfg) {
  if (!cfg || formHydrated) return;
  formHydrated = true;
  document.getElementById('cfg-model').value = cfg.model || 'gemini-helium';
  document.getElementById('cfg-effort').value = cfg.effort || 'medium';
  document.getElementById('cfg-interval').value = String(cfg.proactive_interval_sec || 20);
  document.getElementById('cfg-persona').value = cfg.persona || 'lively';
  document.getElementById('cfg-voice').value = cfg.voice || 'zh-CN-XiaoyiNeural';
  document.getElementById('cfg-proactive').checked = Boolean(cfg.proactive_enabled);
  document.getElementById('cfg-local-chatter').checked = Boolean(cfg.local_event_chatter);
  document.getElementById('cfg-fb-enabled').checked = Boolean(cfg.fallback_enabled);

  // v6 brain/voice controls
  document.getElementById('cfg-agent-loop').checked = cfg.agent_loop_enabled !== false;
  document.getElementById('cfg-loop-steps').value = String(cfg.agent_loop_max_steps || 3);
  document.getElementById('lbl-loop-steps').textContent = String(cfg.agent_loop_max_steps || 3);
  document.getElementById('cfg-voice-trigger').value = cfg.voice_trigger_mode || 'continuous';
  document.getElementById('cfg-wake-words').value = cfg.wake_words || '晓伊,小伊,小艺,xiaoyi';
  document.getElementById('cfg-ptt-key').value = cfg.ptt_key || 'ralt';

  // Bot & toggles
  document.getElementById('cfg-bot-host').value = cfg.bot_host || '127.0.0.1';
  document.getElementById('cfg-bot-port').value = String(cfg.bot_port || 25565);
  document.getElementById('cfg-bot-user').value = cfg.bot_username || 'Xiaoyi';
  document.getElementById('cfg-bot-owner').value = cfg.bot_owner || '';
  document.getElementById('cfg-bot-bridge').value = cfg.bot_bridge_mode || 'viaproxy';
  document.getElementById('cfg-bot-bridge-port').value = String(cfg.bot_bridge_port || 25566);
  document.getElementById('cfg-survival-reflexes').checked = cfg.survival_reflexes !== false;
  document.getElementById('cfg-auto-corpse-run').checked = Boolean(cfg.auto_corpse_run);
  document.getElementById('cfg-bot-guard').checked = cfg.bot_guard_enabled !== false;
  document.getElementById('cfg-bot-torch').checked = cfg.bot_auto_torch !== false;
  document.getElementById('cfg-bot-sleep').checked = cfg.bot_auto_sleep !== false;
  document.getElementById('cfg-bot-eat').checked = cfg.bot_auto_eat !== false;
  document.getElementById('cfg-bot-chat').checked = cfg.bot_chat_reply !== false;
  document.getElementById('cfg-cpm-emotes').checked = cfg.cpm_emotes_enabled !== false;
  document.getElementById('cfg-hud-enabled').checked = cfg.hud_enabled !== false;
  document.getElementById('cfg-open-panel').checked = cfg.open_panel_on_start !== false;
  document.getElementById('cfg-start-muted').checked = Boolean(cfg.start_muted);
  document.getElementById('bld-mode').value = cfg.build_mode || 'precise';
  document.getElementById('bld-consume').checked = cfg.build_consume_materials !== false;
  document.getElementById('bld-speed').value = String(cfg.build_step_delay_ms || 120);
  document.getElementById('bld-speed-val').textContent = String(cfg.build_step_delay_ms || 120);

  renderFallbackList(cfg);
}

function renderFallbackList(cfg) {
  const el = document.getElementById('fallback-list');
  if (!el) return;
  const provs = cfg.fallback_providers || {};
  const labels = { deepseek: 'DeepSeek', glm: 'GLM 智谱', gemini: 'Gemini API', custom: '自定义兼容' };
  el.innerHTML = Object.entries(provs).map(([k, p]) => {
    const r = fbResults[k];
    const badge = r ? (r.ok ? `${r.latency_ms}ms` : '失败') : (p.has_key ? '已存 Key' : '测速');
    return `
      <div class="fb-row" data-fb="${esc(k)}">
        <label class="toggle-switch">
          <input type="checkbox" class="fb-en" ${p.enabled ? 'checked' : ''} />
          <span class="toggle-track"><span class="toggle-thumb"></span></span>
          <span class="toggle-text">${esc(labels[k] || k)}</span>
        </label>
        <input type="text" class="fb-url" placeholder="Base URL" value="${esc(p.base_url || '')}" />
        <input type="text" class="fb-model" placeholder="Model" value="${esc(p.model || '')}" />
        <input type="password" class="fb-key" placeholder="${esc(p.has_key ? (p.api_key_masked || '已配置') : 'API Key')}" />
        <button class="btn xs" type="button" data-fb-test="${esc(k)}">${esc(badge)}</button>
      </div>`;
  }).join('');
}

// ==================== Main State Rendering ====================

function renderState(s) {
  stateCache = s;
  const cfg = s.config || {};
  const bot = s.bot || {};
  const botState = s.bot_state || bot;
  const connected = Boolean(bot.connected);

  hydrateForms(cfg);

  // Header pills
  document.getElementById('pill-brain').textContent = `${s.model_label || 'Helium'} ${s.effort_label || 'Med'}`;
  const micPill = document.getElementById('pill-mic');
  const vtMode = cfg.voice_trigger_mode || 'continuous';
  micPill.textContent = s.listening ? (vtMode === 'ptt' ? 'PTT 就绪' : vtMode === 'wake_word' ? '唤醒词监听' : '持续收音') : '已静音';
  micPill.className = 'pill ' + (s.listening ? 'ok' : '');

  const botPill = document.getElementById('pill-bot');
  botPill.textContent = connected ? `在线 · ${bot.username || cfg.bot_username || 'Xiaoyi'}` : (bot.starting ? '连接中…' : '未进游戏');
  botPill.className = 'pill ' + (connected ? 'ok' : (bot.starting ? 'warn' : ''));
  document.getElementById('top-live-dot')?.classList.toggle('online', connected);

  const vm = cfg.vision_mode || 'smart';
  const vmText = vm === 'smart' ? (connected ? '省流停看屏' : '智能看屏') : (vm === 'always' ? '始终看屏' : '关闭看屏');
  document.getElementById('pill-vision').textContent = vmText;
  document.getElementById('vision-hint-pill').textContent = vmText;

  const cpmPill = document.getElementById('pill-cpm');
  cpmPill.textContent = s.env?.cpm_installed ? 'CPM 26.2' : '待装 CPM';
  cpmPill.className = 'pill hidden-sm ' + (s.env?.cpm_installed ? 'ok' : 'warn');
  document.getElementById('cpm-status-line').textContent = s.env?.cpm_installed ? 'CPM 26.2 就绪' : '可点击联机页安装 CPM';

  // Topbar buttons
  document.getElementById('lbl-bot-connect').textContent = connected ? '断开伙伴' : (bot.starting ? '连接中…' : '连接伙伴');
  document.getElementById('btn-bot-connect').className = 'btn ' + (connected ? 'danger-soft' : 'primary');
  document.getElementById('lbl-mic').textContent = s.listening ? '静音' : '开麦';
  document.getElementById('btn-mic').className = 'btn ' + (s.listening ? 'primary-soft' : '');

  // Skin stage sync
  if (cfg.skin_variant) render3DSkin(cfg.skin_variant);

  // Vitals
  const hp = connected ? Number(bot.hp ?? 20) : 0;
  const food = connected ? Number(bot.food ?? 20) : 0;
  document.getElementById('bar-hp').style.width = `${Math.max(0, Math.min(100, (hp / 20) * 100))}%`;
  document.getElementById('bar-food').style.width = `${Math.max(0, Math.min(100, (food / 20) * 100))}%`;
  document.getElementById('val-hp').textContent = connected ? `${hp}/20` : '--';
  document.getElementById('val-food').textContent = connected ? `${food}/20` : '--';
  document.getElementById('meta-pos').textContent = connected && bot.pos ? `${Math.round(bot.pos.x)}, ${Math.round(bot.pos.y)}, ${Math.round(bot.pos.z)}` : '未连接';
  document.getElementById('meta-dist').textContent = connected && bot.ownerDist != null ? `${bot.ownerDist}m` : '--';
  const tod = Number(bot.timeOfDay ?? 0);
  document.getElementById('meta-time').textContent = connected ? (tod >= 12541 && tod <= 23458 ? '夜晚' : '白天') : '--';
  document.getElementById('meta-model').textContent = `${s.model_label || 'Helium'} ${s.effort_label || 'Med'}`;

  // Mode & preset highlights
  const activeMode = botState.mode || s.companion_mode || cfg.companion_mode || 'follow';
  document.querySelectorAll('#sidebar-mode-pills .mm-pill').forEach((b) => b.classList.toggle('active', b.dataset.mode === activeMode));
  const bm = document.getElementById('brain-mode-pill');
  if (bm) bm.textContent = MODE_LABELS[activeMode] || activeMode;
  document.getElementById('btn-guard')?.classList.toggle('active', Boolean(bot.guardEnabled ?? cfg.bot_guard_enabled));

  const presetId = s.active_preset || cfg.active_preset || 'co_op';
  document.querySelectorAll('[data-preset]').forEach((b) => b.classList.toggle('active', b.dataset.preset === presetId));
  document.querySelectorAll('[data-vision]').forEach((b) => b.classList.toggle('active', b.dataset.vision === vm));
  const vsfx = s.voice_sfx_mode || cfg.voice_sfx_mode || 'edge_tts';
  document.querySelectorAll('[data-vsfx]').forEach((b) => b.classList.toggle('active', b.dataset.vsfx === vsfx));
  const qs = s.quota_saver_mode || cfg.quota_saver_mode || 'balanced';
  document.querySelectorAll('[data-qsaver]').forEach((b) => b.classList.toggle('active', b.dataset.qsaver === qs));

  // Closed-loop Agent status & trace
  renderAgentLoop(s.agent_loop);

  // Context stats & quota pill
  const cs = s.context_stats || {};
  const turns = Number(cs.turn_count || 0), maxT = Math.max(1, Number(cs.max_turns || 36));
  document.getElementById('ctx-status-sub').textContent = `当前上下文：${turns} / ${maxT} 轮 · 自动压缩 ${cs.compaction_count || 0} 次`;
  document.getElementById('ctx-eco-pill').textContent = `持久副脑 ${cs.eco_turns || 0} 轮`;
  document.getElementById('ctx-prog-bar').style.width = `${Math.min(100, Math.round((turns / maxT) * 100))}%`;

  const qStats = s.quota_stats || {};
  document.getElementById('quota-stats-pill').textContent = `省图 ${qStats.vision_skipped_idle || 0} · 副脑 ${qStats.eco_routed || 0}`;

  // Bilibili Cookie badge
  const ckBadge = document.getElementById('bili-cookie-badge');
  if (ckBadge) ckBadge.textContent = cfg.has_bilibili_cookie ? '已配置 Cookie' : '未配置 Cookie';

  // LAN detect & ViaProxy line
  const lanPill = document.getElementById('lan-detect-pill');
  if (lanPill) lanPill.textContent = s.detected_lan_port ? `填入端口 ${s.detected_lan_port}` : '等待局域网端口…';
  const vp = s.env?.viaproxy || {};
  document.getElementById('vp-status-line').textContent =
    `ViaProxy: ${vp.ready ? '就绪' : '未安装'} · Node deps: ${s.env?.bot_deps_installed ? '就绪' : '缺失'} · 本机图标库: ${s.env?.mc_icons?.ready ? `${s.env.mc_icons.item_count}物品/${s.env.mc_icons.block_count}方块` : '未定位26.2.jar'}`;

  const rs = botState.reflex_stats || {};
  document.getElementById('reflex-stats-pill').textContent =
    `水桶救命 ${rs.mlgSaves || 0} · 躲爆 ${rs.creeperDodges || 0} · 深暗 ${rs.deepDarkAvoids || 0}`;

  // Usage line
  const u = s.last_usage || {};
  document.getElementById('usage-mini').textContent = u.engine
    ? `${u.engine}${u.duration_sec ? ` · ${Number(u.duration_sec).toFixed(1)}s` : ''}`
    : 'Helium 闭环就绪';

  // Sub-sections
  renderPlanTimeline(s, bot, botState, connected);
  renderHotbarAndInventory(s, bot, connected);
  renderSharedChests(s.shared_chests || []);
  renderCraftSuggestions(s.craft_suggestions || []);
  renderWaypoints(s.waypoints || []);
  renderMemoryNotes(s.memory_notes || []);
  renderChatFeed(s.chat_history || []);
  renderBuildStatus(bot.buildStatus || null, s.build_checkpoint || null);
  renderDiagnostics(s, botState, connected);
  if (currentDeckTab === 'radar') {
    drawRadar(bot.radar, Boolean(bot.inDeepDark), connected);
  }
}

function renderAgentLoop(loop) {
  const pill = document.getElementById('agent-loop-pill');
  const brainSt = document.getElementById('brain-loop-status');
  const traceEl = document.getElementById('agent-loop-trace');
  const active = Boolean(loop?.active);
  const trace = Array.isArray(loop?.trace) ? loop.trace : [];
  const sig = `${active}|${loop?.step || 0}|${trace.map((t) => `${t.step}:${t.action}:${t.ok}`).join(',')}`;
  if (sig === lastLoopSig) return;
  lastLoopSig = sig;

  if (pill) {
    pill.textContent = active ? `闭环纠错 ${loop.step}/${loop.max_steps}` : (trace.length > 1 ? `上次闭环 ${trace.length} 步` : '闭环待命');
    pill.className = 'pill ' + (active ? 'info' : 'soft');
  }
  if (brainSt) brainSt.textContent = active ? `执行第 ${loop.step}/${loop.max_steps} 步` : '待命';
  if (!traceEl) return;
  if (!trace.length || (trace.length === 1 && trace[0].ok && !active)) {
    traceEl.classList.add('hidden');
    return;
  }
  traceEl.classList.remove('hidden');
  traceEl.innerHTML = `<strong>闭环轨迹：</strong>` + trace.map((t) =>
    `<span class="trace-chip ${t.ok ? 'ok' : 'fail'}">#${t.step} ${esc(t.action)} ${t.ok ? '✓' : '✗'}</span>`
  ).join('<span>→</span>');
}

function renderPlanTimeline(s, bot, botState, connected) {
  const steps = Array.isArray(botState.plan_steps) && botState.plan_steps.length
    ? botState.plan_steps
    : (Array.isArray(bot.taskSteps) ? bot.taskSteps : []);
  const sig = `${connected}|${bot.activeTask?.detail || ''}|${steps.map((x) => `${x.title || x.text}:${x.status}`).join('|')}`;
  if (sig === lastTaskSig) return;
  lastTaskSig = sig;
  document.getElementById('task-summary').textContent = bot.activeTask?.detail || (connected ? '在线空闲 · 随时喊我' : '未连接实体伙伴');
  const el = document.getElementById('task-steps');
  if (!steps.length) {
    el.innerHTML = '<div class="empty-tip">暂无执行中的多步任务。</div>';
    return;
  }
  el.innerHTML = steps.map((st) => `
    <div class="plan-step ${esc(st.status || 'pending')}">
      <span>${st.status === 'done' ? '✓' : st.status === 'failed' ? '✗' : st.status === 'active' ? '●' : '○'}</span>
      <span>${esc(st.title || st.text || '')}</span>
    </div>`).join('');
}

function renderHotbarAndInventory(s, bot, connected) {
  const inv = Array.isArray(bot.inventory) ? bot.inventory : [];
  const hbEl = document.getElementById('hotbar-strip');
  const invCountEl = document.getElementById('inv-count');
  const used = inv.filter(Boolean).length;
  invCountEl.textContent = connected ? `${used}/36` : '离线';
  document.getElementById('btn-scan-chests')?.classList.toggle('hidden', !connected);
  document.getElementById('btn-equip-best')?.classList.toggle('hidden', !connected);

  // Hotbar slots 27..35
  const hbHtml = [];
  for (let i = 27; i < 36; i++) {
    const it = inv[i];
    if (it && it.name) {
      hbHtml.push(`<div class="hb-slot filled ${classifyItem(it.name)}" title="${esc(zhItemName(it.name, it.displayName))} ×${it.count}">${mcIconHtml(it.name, it.count)}</div>`);
    } else {
      hbHtml.push('<div class="hb-slot"></div>');
    }
  }
  hbEl.innerHTML = hbHtml.join('');

  // Full deck inventory or save summary
  const saveEl = document.getElementById('save-overview');
  const bpEl = document.getElementById('backpack-section');
  if (!connected) {
    saveEl.classList.remove('hidden');
    bpEl.classList.add('hidden');
    const sum = s.save_summary || {};
    saveEl.innerHTML = `
      <div class="save-tile"><span>存档</span><strong>${esc(sum.world_name || '未读取')}</strong></div>
      <div class="save-tile"><span>维度</span><strong>${esc(DIM_LABELS[sum.dimension] || sum.dimension || '--')}</strong></div>
      <div class="save-tile"><span>天数</span><strong class="mono">${esc(sum.day ?? '--')}</strong></div>
      <div class="save-tile"><span>死亡次数</span><strong class="mono">${esc(sum.deaths ?? '--')}</strong></div>`;
    return;
  }

  saveEl.classList.add('hidden');
  bpEl.classList.remove('hidden');

  const armor = Array.isArray(bot.armor) ? bot.armor : [];
  const eqDef = [
    ['头盔', armor[0]], ['胸甲', armor[1]], ['护腿', armor[2]], ['靴子', armor[3]],
    ['副手', bot.offhand], ['主手', bot.heldItem],
  ];
  document.getElementById('equip-strip').innerHTML = eqDef.map(([label, it]) =>
    it && it.name
      ? `<div class="eq-slot" title="${esc(label + ' · ' + zhItemName(it.name))}">${mcIconHtml(it.name, null, 'mc-px-icon sm')}<span>${esc(label)}</span></div>`
      : `<div class="eq-slot"><span>${esc(label)}</span><span style="opacity:.45">空</span></div>`
  ).join('');

  const slotsHtml = [];
  for (let i = 0; i < 36; i++) {
    const it = inv[i];
    if (it && it.name) {
      slotsHtml.push(`<div class="inv-slot filled ${classifyItem(it.name)}" title="${esc(zhItemName(it.name, it.displayName))} (${esc(it.name)}) ×${it.count}">${mcIconHtml(it.name, it.count)}</div>`);
    } else {
      slotsHtml.push('<div class="inv-slot"></div>');
    }
  }
  document.getElementById('inv-grid').innerHTML = slotsHtml.join('');
}

function renderSharedChests(chests) {
  document.getElementById('lbl-inv-chests').textContent = `箱子 (${chests.length})`;
  const sig = chests.map((c) => `${c.x},${c.y},${c.z}:${(c.items || []).length}`).join('|');
  if (sig === lastChestSig) return;
  lastChestSig = sig;
  const el = document.getElementById('shared-chests-grid');
  if (!chests.length) {
    el.innerHTML = '<div class="empty-tip">尚未扫描到共享箱子。</div>';
    return;
  }
  el.innerHTML = chests.slice(0, 12).map((c) => {
    const top = (c.items || []).slice(0, 6).map((it) => `${esc(zhItemName(it.name))}×${it.count}`).join('、');
    return `<div class="chest-card"><strong>${esc(c.label || c.kind || '箱子')}</strong> <span class="mono card-sub">(${c.x},${c.y},${c.z})</span><div class="card-sub">${top || '空箱'}</div></div>`;
  }).join('');
}

function renderCraftSuggestions(list) {
  document.getElementById('lbl-inv-craft').textContent = list.length ? `合成 (${list.length})` : '合成';
  const sig = list.map((x) => x.id).join(',');
  if (sig === lastCraftSig) return;
  lastCraftSig = sig;
  const el = document.getElementById('craft-list');
  if (!list.length) {
    el.innerHTML = '<div class="empty-tip">暂无可合成推荐。</div>';
    return;
  }
  el.innerHTML = list.map((it) => `
    <div class="craft-card">
      <div class="title-with-ic">${mcIconHtml(it.id, null, 'mc-px-icon sm')}<span>${esc(it.zh || zhItemName(it.id))}</span></div>
      <button class="btn xs primary-soft" data-craft-id="${esc(it.id)}">合成</button>
    </div>`).join('');
}

function renderWaypoints(wps) {
  const sig = wps.map((w) => `${w.name}:${w.x},${w.y},${w.z}`).join('|');
  if (sig === lastWpSig) return;
  lastWpSig = sig;
  const el = document.getElementById('waypoints-list');
  if (!wps.length) {
    el.innerHTML = '<div class="empty-tip">暂无传送点。</div>';
    return;
  }
  el.innerHTML = wps.map((w) => `
    <span class="wp-chip" data-wp-go="${esc(w.name)}">
      <strong>${esc(w.name)}</strong>
      <span class="mono card-sub">${Math.round(w.x)},${Math.round(w.y)},${Math.round(w.z)}</span>
      <button class="wp-del" type="button" data-wp-del="${esc(w.name)}" aria-label="删除">×</button>
    </span>`).join('');
}

function renderMemoryNotes(notes) {
  document.getElementById('memory-count').textContent = String(notes.length);
  const sig = notes.map((n) => `${n.id}:${n.text}`).join('|');
  if (sig === lastMemSig) return;
  lastMemSig = sig;
  const el = document.getElementById('memory-list');
  if (!notes.length) {
    el.innerHTML = '<div class="empty-tip">还没有长期记忆便签。</div>';
    return;
  }
  el.innerHTML = notes.map((n) => `
    <div class="mem-item">
      <span class="mem-tag">${esc(n.tag || '记忆')}</span>
      <span class="txt" title="${esc(n.text)}">${esc(n.text)}</span>
      <button class="wp-del" type="button" data-mem-del="${esc(n.id)}" aria-label="删除">×</button>
    </div>`).join('');
}

function renderChatFeed(hist) {
  const sig = `${hist.length}|${hist[hist.length - 1]?.text || ''}`;
  if (sig === lastChatSig) return;
  lastChatSig = sig;
  const el = document.getElementById('chat-feed');
  if (!hist.length) {
    el.innerHTML = '<div class="empty-tip">还没有对话记录。按 Alt+V 开麦或在下方发句话试试～</div>';
    return;
  }
  el.innerHTML = hist.slice(-40).map((m) => `
    <div class="chat-msg ${m.role === 'user' ? 'user' : 'assistant'}">
      <div class="chat-meta"><span>${esc(m.speaker || (m.role === 'user' ? '你' : '晓伊'))}</span>${m.meta ? `<span>${esc(m.meta)}</span>` : ''}</div>
      <div>${esc(m.text)}</div>
    </div>`).join('');
  el.scrollTop = el.scrollHeight;
}

function renderDiagnostics(s, botState, connected) {
  const items = [
    ['AGY 主脑', `${s.model_label || 'Helium'} ${s.effort_label || 'Med'}`, 'ok'],
    ['实体连接', connected ? '已连入 26.2' : '离线待机', connected ? 'ok' : 'warn'],
    ['ViaProxy 桥接', s.env?.viaproxy?.ready ? '就绪' : '未安装', s.env?.viaproxy?.ready ? 'ok' : 'err'],
    ['CPM 3D 模组', s.env?.cpm_installed ? '已安装 26.2' : '未安装', s.env?.cpm_installed ? 'ok' : 'warn'],
    ['本机 26.2 图标库', s.env?.mc_icons?.ready ? `${s.env.mc_icons.item_count} 物品` : '未找到', s.env?.mc_icons?.ready ? 'ok' : 'warn'],
    ['语音监听', s.env?.mic_ready ? '麦克风就绪' : (s.env?.mic_error || '未启用'), s.env?.mic_ready ? 'ok' : 'warn'],
    ['Skinview3D 引擎', useWebglSkin ? 'WebGL 硬件加速' : 'CSS3D 回退', useWebglSkin ? 'ok' : 'warn'],
    ['闭环自纠错', s.config?.agent_loop_enabled !== false ? `开启 (最多 ${s.config?.agent_loop_max_steps || 3} 步)` : '已关闭', s.config?.agent_loop_enabled !== false ? 'ok' : 'warn'],
    ['最近伤害来源', botState.combat_stats?.lastAttacker || '无', 'ok'],
  ];
  const sig = items.map((x) => x.join(':')).join('|');
  if (sig === lastDiagSig) return;
  lastDiagSig = sig;
  const okCount = items.filter((x) => x[2] === 'ok').length;
  document.getElementById('diag-summary-pill').textContent = `${okCount}/${items.length} 项正常`;
  document.getElementById('diag-grid').innerHTML = items.map(([k, v, st]) =>
    `<div class="diag-card ${st}"><div class="dt">${esc(k)}</div><div class="dv">${esc(v)}</div></div>`
  ).join('');
  document.getElementById('telemetry-line').textContent =
    `上下文 ${s.context_stats?.turn_count || 0}/${s.context_stats?.max_turns || 36} · 压缩 ${s.context_stats?.compaction_count || 0} 次 · 省字 ${s.quota_stats?.delta_chars_saved || 0}`;
}

// ==================== Logs ====================

function classifyLogLine(line) {
  const s = String(line || '').toUpperCase();
  if (s.includes('ERROR') || s.includes('EXCEPTION') || s.includes('TRACEBACK')) return 'ERROR';
  if (s.includes('WARN')) return 'WARN';
  return 'INFO';
}

function renderLogs() {
  const el = document.getElementById('log-box');
  if (!el) return;
  const filtered = cachedLogLines.filter((ln) => currentLogFilter === 'ALL' || classifyLogLine(ln) === currentLogFilter);
  el.innerHTML = filtered.length
    ? filtered.map((ln) => {
        const cls = classifyLogLine(ln) === 'ERROR' ? 'err' : (classifyLogLine(ln) === 'WARN' ? 'warn' : 'info');
        return `<div class="log-line ${cls}">${esc(ln)}</div>`;
      }).join('')
    : '<div class="empty-tip">暂无匹配日志</div>';
  el.scrollTop = el.scrollHeight;
}

function setLogFilter(lvl) {
  currentLogFilter = lvl;
  document.querySelectorAll('.lf-btn').forEach((b) => b.classList.toggle('active', b.dataset.lvl === lvl));
  renderLogs();
}

async function loadLogs() {
  try {
    const out = await api('/api/logs?limit=180');
    cachedLogLines = out.lines || [];
    renderLogs();
  } catch {}
}

// ==================== 2D Tactical Radar ====================

function drawRadar(radar, inDeepDark, connected) {
  const canvas = document.getElementById('radar-canvas');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  const W = canvas.width, H = canvas.height, cx = W / 2, cy = H / 2, R = Math.min(W, H) / 2 - 10;
  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = inDeepDark ? '#07222c' : (document.documentElement.getAttribute('data-theme') === 'sakura' ? '#f6eeec' : '#0b0e14');
  ctx.beginPath(); ctx.arc(cx, cy, R, 0, Math.PI * 2); ctx.fill();
  ctx.strokeStyle = 'rgba(148,163,184,0.22)';
  ctx.lineWidth = 1;
  [0.33, 0.66, 1].forEach((f) => { ctx.beginPath(); ctx.arc(cx, cy, R * f, 0, Math.PI * 2); ctx.stroke(); });
  ctx.beginPath(); ctx.moveTo(cx - R, cy); ctx.lineTo(cx + R, cy); ctx.moveTo(cx, cy - R); ctx.lineTo(cx, cy + R); ctx.stroke();

  if (!connected || !radar) return;
  const range = Number(radar.range || 24);
  document.getElementById('radar-range-pill').textContent = `${range}m`;
  const plot = (dx, dz, col, r) => {
    const px = cx + (dx / range) * R, py = cy + (dz / range) * R;
    if (Math.hypot(px - cx, py - cy) > R) return;
    ctx.fillStyle = col;
    ctx.beginPath(); ctx.arc(px, py, r, 0, Math.PI * 2); ctx.fill();
  };
  for (const pt of radar.points || []) plot(pt.dx, pt.dz, pt.kind === 'chest' ? '#fbbf24' : '#c084fc', 3.5);
  for (const e of radar.entities || []) {
    const col = e.kind === 'owner' ? '#38bdf8' : e.kind === 'hostile' ? '#f87171' : e.kind === 'warden' ? '#c084fc' : e.kind === 'villager' ? '#34d399' : '#94a3b8';
    plot(e.dx, e.dz, col, e.kind === 'owner' ? 5 : 3.8);
  }
  ctx.fillStyle = '#1bd96a';
  ctx.beginPath(); ctx.arc(cx, cy, 4.5, 0, Math.PI * 2); ctx.fill();
}

// ==================== Blueprints & Builder ====================

function renderBuildStatus(bs, ckpt) {
  const ck = document.getElementById('build-checkpoint-banner');
  if (ck) {
    const show = ckpt && ckpt.has_checkpoint && (!bs || bs.status === 'idle');
    ck.classList.toggle('hidden', !show);
    if (show) {
      document.getElementById('ckpt-title').textContent = `断点：${ckpt.name || '未完成建造'}`;
      document.getElementById('ckpt-desc').textContent = `进度 ${ckpt.current_index || 0}/${ckpt.total_blocks || 0}`;
    }
  }
  if (!bs) return;
  const total = Number(bs.totalBlocks || 0), idx = Number(bs.currentIndex || 0);
  const pct = total > 0 ? Math.min(100, Math.round((idx / total) * 100)) : 0;
  document.getElementById('build-state-pill').textContent = bs.status || '空闲';
  document.getElementById('bld-prog-bar').style.width = `${pct}%`;
  document.getElementById('bld-prog-pct').textContent = `${pct}%`;
  document.getElementById('bld-prog-text').textContent = bs.lastMessage || (total ? `${idx}/${total} 块` : '等待开始施工');
}

async function loadSchematics(force = false) {
  if (schCatalogLoaded && !force) return;
  try {
    const d = await api('/api/schematics');
    schCatalogLoaded = true;
    const filesEl = document.getElementById('sch-files-list');
    const files = d.files || [];
    filesEl.innerHTML = files.length
      ? files.map((f) => `<button class="bp-item" type="button" data-bp-source="${esc(f.source)}" data-bp-id="${esc(f.id)}"><strong>${esc(f.name)}</strong><small>${esc(f.kind)} · ${esc(f.size_kb)} KB</small></button>`).join('')
      : '<div class="empty-tip">暂未扫描到投影文件。</div>';
    document.getElementById('sch-presets-list').innerHTML = (d.presets || []).map((p) =>
      `<button class="bp-item" type="button" data-bp-source="preset" data-bp-id="${esc(p.id)}"><strong>${esc(p.name)}</strong><small class="mono">${p.size.x}×${p.size.y}×${p.size.z} · ${p.total_blocks} 块</small></button>`
    ).join('');
    if (!currentBp && (d.presets || []).length) selectBlueprint('preset', d.presets[0].id);
  } catch (e) { toast('读取投影失败：' + e.message, true); }
}

function renderBlueprintMaterials(mats) {
  const el = document.getElementById('bp-materials');
  if (!el) return;
  if (!mats.length) { el.innerHTML = '<div class="empty-tip">无材料需求</div>'; return; }
  el.innerHTML = mats.map((m) => {
    const key = stripMcNs(m.id);
    const d = currentMatDiff[key] || null;
    const rawSt = d ? String(d.status || '').toLowerCase() : '';
    const st = rawSt === 'ok' || rawSt === 'enough' ? 'enough' : rawSt === 'partial' ? 'partial' : (d ? 'missing' : '');
    const suffix = d ? ` (${Number(d.have_bot || 0) + Number(d.have_chest || 0)}/${d.need || m.count})` : '';
    return `<span class="mat-chip ${st}">${mcIconHtml(key, null, 'mc-px-icon sm')}<span>${esc(d?.zh || m.zh)}</span><b class="mono">×${m.count}${esc(suffix)}</b></span>`;
  }).join('');
}

async function fetchMaterialDiff(source, id, rotation) {
  try {
    const out = await api('/api/schematics/material_diff', { method: 'POST', body: JSON.stringify({ source, id, rotation }) });
    if (out.ok && Array.isArray(out.items)) {
      currentMatDiff = {};
      for (const it of out.items) currentMatDiff[stripMcNs(it.id)] = it;
      if (currentBp?.summary?.materials) renderBlueprintMaterials(currentBp.summary.materials);
    }
  } catch {}
}

async function selectBlueprint(source, id, rotation = 0) {
  document.querySelectorAll('.bp-item').forEach((b) => b.classList.toggle('active', b.dataset.bpId === id && b.dataset.bpSource === source));
  document.querySelectorAll('.rot-group .seg-btn').forEach((b) => b.classList.toggle('active', Number(b.dataset.rot) === rotation));
  try {
    const out = await api('/api/schematics/inspect', { method: 'POST', body: JSON.stringify({ source, id, rotation, y: 0 }) });
    const bp = out.blueprint;
    currentBp = { source, id, rotation, summary: bp, layer: bp.layer_slice };
    currentMatDiff = {};
    document.getElementById('bp-title').textContent = bp.name;
    document.getElementById('bp-meta').textContent = bp.description || '内置已校验蓝图';
    document.getElementById('bp-size-pill').textContent = `${bp.size.x} × ${bp.size.y} × ${bp.size.z}`;
    document.getElementById('bp-block-count').textContent = `共 ${bp.total_blocks} 块`;
    const warn = document.getElementById('bp-warn-line');
    if (bp.entity_count > 0 || bp.tile_entity_count > 0) {
      warn.classList.remove('hidden');
      warn.textContent = `含 ${bp.tile_entity_count || 0} 个方块实体 / ${bp.entity_count || 0} 个实体`;
    } else warn.classList.add('hidden');
    const slider = document.getElementById('layer-slider');
    slider.max = Math.max(0, (bp.size.y || 1) - 1);
    slider.value = 0;
    document.getElementById('layer-label').textContent = `Y 层：1 / ${Math.max(1, bp.size.y || 1)}`;
    drawLayerCanvas(bp.layer_slice);
    renderBlueprintMaterials(bp.materials || []);
    fetchMaterialDiff(source, id, rotation);
  } catch (e) { toast('解析蓝图失败：' + e.message, true); }
}

function setBpRotation(deg) { if (currentBp) selectBlueprint(currentBp.source, currentBp.id, deg); }

function onLayerSliderChange(yVal) {
  if (!currentBp) return;
  const y = Number(yVal);
  const total = Math.max(1, currentBp.summary?.size?.y || 1);
  document.getElementById('layer-label').textContent = `Y 层：${y + 1} / ${total}`;
  clearTimeout(layerTimer);
  layerTimer = setTimeout(async () => {
    try {
      const out = await api('/api/schematics/layer', { method: 'POST', body: JSON.stringify({ source: currentBp.source, id: currentBp.id, rotation: currentBp.rotation, y }) });
      if (out.layer) drawLayerCanvas(out.layer);
    } catch {}
  }, 80);
}

function drawLayerCanvas(layer) {
  const canvas = document.getElementById('layer-canvas');
  if (!canvas || !layer) return;
  const ctx = canvas.getContext('2d');
  const W = canvas.width, H = canvas.height;
  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = document.documentElement.getAttribute('data-theme') === 'sakura' ? '#f6eeec' : '#0b0e14';
  ctx.fillRect(0, 0, W, H);
  const cells = layer.cells || [];
  const bw = Math.max(1, Number(layer.width || layer.size_x || 1));
  const bd = Math.max(1, Number(layer.depth || layer.size_z || 1));
  const cell = Math.max(6, Math.min(28, Math.floor(Math.min((W - 36) / bw, (H - 32) / bd))));
  const ox = Math.floor((W - bw * cell) / 2), oz = Math.floor((H - bd * cell) / 2);
  layerMeta = { cell, ox, oz, bw, bd, cells };
  ctx.strokeStyle = 'rgba(148,163,184,0.12)';
  for (let x = 0; x <= bw; x++) { ctx.beginPath(); ctx.moveTo(ox + x * cell, oz); ctx.lineTo(ox + x * cell, oz + bd * cell); ctx.stroke(); }
  for (let z = 0; z <= bd; z++) { ctx.beginPath(); ctx.moveTo(ox, oz + z * cell); ctx.lineTo(ox + bw * cell, oz + z * cell); ctx.stroke(); }
  const counts = new Map();
  for (const c of cells) {
    const id = stripMcNs(c.id || c.name || c.block);
    const col = getBlockHexColor(id) || '#64748b';
    ctx.fillStyle = col;
    ctx.fillRect(ox + c.x * cell + 1, oz + c.z * cell + 1, cell - 2, cell - 2);
    counts.set(id, (counts.get(id) || 0) + 1);
  }
  document.getElementById('layer-legend').innerHTML = Array.from(counts.entries()).slice(0, 8).map(([id, cnt]) =>
    `<span><i class="pl-sw" style="background:${getBlockHexColor(id) || '#64748b'}"></i>${esc(zhItemName(id))}×${cnt}</span>`
  ).join('');
}

function initLayerHoverAndDrop() {
  const canvas = document.getElementById('layer-canvas');
  const tip = document.getElementById('layer-tooltip');
  const read = document.getElementById('layer-readout');
  canvas?.addEventListener('pointermove', (e) => {
    if (!layerMeta) return;
    const rect = canvas.getBoundingClientRect();
    const sx = (e.clientX - rect.left) * (canvas.width / rect.width);
    const sy = (e.clientY - rect.top) * (canvas.height / rect.height);
    const gx = Math.floor((sx - layerMeta.ox) / layerMeta.cell);
    const gz = Math.floor((sy - layerMeta.oz) / layerMeta.cell);
    if (gx >= 0 && gx < layerMeta.bw && gz >= 0 && gz < layerMeta.bd) {
      read?.classList.remove('hidden');
      if (read) read.textContent = `X:${gx} Z:${gz}`;
      const hit = layerMeta.cells.find((c) => c.x === gx && c.z === gz);
      if (hit && tip) {
        tip.classList.remove('hidden');
        tip.style.left = `${Math.min(rect.width - 120, e.clientX - rect.left + 12)}px`;
        tip.style.top = `${Math.max(4, e.clientY - rect.top - 28)}px`;
        tip.textContent = zhItemName(hit.id || hit.name || hit.block);
      } else tip?.classList.add('hidden');
    } else {
      read?.classList.add('hidden'); tip?.classList.add('hidden');
    }
  });
  canvas?.addEventListener('pointerleave', () => { read?.classList.add('hidden'); tip?.classList.add('hidden'); });
  const dz = document.getElementById('drop-zone');
  dz?.addEventListener('dragover', (e) => { e.preventDefault(); });
  dz?.addEventListener('drop', (e) => { e.preventDefault(); if (e.dataTransfer?.files?.[0]) uploadSchematicFile(e.dataTransfer.files[0]); });
}

async function uploadSchematicFile(file) {
  if (!file) return;
  const buf = await file.arrayBuffer();
  const bytes = new Uint8Array(buf);
  let bin = '';
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  try {
    const out = await api('/api/schematics/upload', { method: 'POST', body: JSON.stringify({ filename: file.name, content_b64: btoa(bin) }) });
    toast(out.message || '上传成功');
    await loadSchematics(true);
    if (out.blueprint?.id) selectBlueprint(out.blueprint.source, out.blueprint.id);
  } catch (e) { toast('上传失败：' + e.message, true); }
}

async function generateAiBlueprint() {
  const inp = document.getElementById('nl-arch-input');
  const desc = inp.value.trim();
  if (!desc) return toast('请输入建筑描述', true);
  try {
    const out = await api('/api/schematics/generate', { method: 'POST', body: JSON.stringify({ description: desc }) });
    toast(out.message || '生成成功'); inp.value = '';
    await loadSchematics(true);
    if (out.blueprint?.id) selectBlueprint(out.blueprint.source, out.blueprint.id);
  } catch (e) { toast('生成失败：' + e.message, true); }
}

async function parseBilibiliBlueprint() {
  const inp = document.getElementById('bili-url-input');
  const box = document.getElementById('bili-result');
  const diagBox = document.getElementById('bili-diag');
  const url = (inp?.value || '').trim();
  if (!url) return toast('请粘贴 B 站链接或 BV 号', true);
  try {
    const out = await api('/api/schematics/bilibili', { method: 'POST', body: JSON.stringify({ url, allow_ai_draft: true }) });
    if (diagBox && Array.isArray(out.diagnostics) && out.diagnostics.length) {
      diagBox.classList.remove('hidden'); diagBox.textContent = '抓取诊断：' + out.diagnostics.join('；');
    }
    if (box) { box.classList.remove('hidden'); box.textContent = out.message || out.warning || '解析完成'; }
    if (out.blueprint?.id) { await loadSchematics(true); selectBlueprint(out.blueprint.source, out.blueprint.id); }
  } catch (e) { toast('解析失败：' + e.message, true); }
}

async function saveBilibiliCookie() {
  const val = (document.getElementById('bili-cookie-input')?.value || '').trim();
  if (!val) return;
  try {
    await api('/api/config', { method: 'POST', body: JSON.stringify({ bilibili_cookie: val }) });
    document.getElementById('bili-cookie-input').value = '';
    toast('已保存 Cookie'); await refreshState();
  } catch (e) { toast(e.message, true); }
}

async function clearBilibiliCookie() {
  try { await api('/api/config', { method: 'POST', body: JSON.stringify({ clear_bilibili_cookie: true }) }); toast('已清除 Cookie'); await refreshState(); }
  catch (e) { toast(e.message, true); }
}

async function startBuildCurrent() {
  if (!currentBp) return toast('请先选择蓝图', true);
  try {
    const out = await api('/api/build/start', {
      method: 'POST',
      body: JSON.stringify({
        source: currentBp.source, id: currentBp.id, rotation: currentBp.rotation,
        anchor: document.getElementById('bld-anchor').value,
        origin: { x: Number(document.getElementById('bld-x').value || 0), y: Number(document.getElementById('bld-y').value || 64), z: Number(document.getElementById('bld-z').value || 0) },
        mode: document.getElementById('bld-mode').value,
        consumeMaterials: document.getElementById('bld-consume').checked,
        delayMs: Number(document.getElementById('bld-speed').value || 120),
      }),
    });
    toast(out.message || '已下发建造'); await refreshState();
  } catch (e) { toast(e.message, true); }
}

async function buildCmd(cmd) { try { const out = await api(`/api/build/${cmd}`, { method: 'POST', body: '{}' }); toast(out.message || '已执行'); await refreshState(); } catch (e) { toast(e.message, true); } }
async function resumeBuildCheckpoint() { try { const out = await api('/api/build/resume_checkpoint', { method: 'POST', body: '{}' }); toast(out.message || '已恢复建造'); await refreshState(); } catch (e) { toast(e.message, true); } }

// ==================== Action Helpers ====================

async function refreshState() { try { renderState(await api('/api/state')); } catch {} }
async function sendCmd(action, extra = {}) { try { const out = await api('/api/command', { method: 'POST', body: JSON.stringify({ action, ...extra }) }); if (out.message) toast(out.message); await refreshState(); } catch (e) { toast(e.message, true); } }
async function sendChatInput() {
  const inp = document.getElementById('chat-input');
  const text = (inp?.value || '').trim();
  if (!text) return;
  inp.value = '';
  await sendCmd('send_chat', { text });
}
async function sendQuickPrompt(text) { await sendCmd('send_chat', { text }); }
async function toggleBotConnect() {
  const connected = Boolean(stateCache?.bot?.connected);
  try { await api(connected ? '/api/bot/disconnect' : '/api/bot/connect', { method: 'POST', body: '{}' }); await refreshState(); }
  catch (e) { toast(e.message, true); }
}
async function botAction(payload) { try { const out = await api('/api/bot/action', { method: 'POST', body: JSON.stringify(payload) }); toast(out.message || '已执行'); await refreshState(); } catch (e) { toast(e.message, true); } }
async function triggerEmote(target, pose) { setStagePose(pose || 'wave', 2200); await botAction({ action: 'emote', target }); }
async function runWorkflow(planId, label) { await botAction({ action: 'plan', target: planId, name: label }); }
async function applyPreset(presetId) { try { const out = await api('/api/preset', { method: 'POST', body: JSON.stringify({ preset: presetId }) }); toast(out.message || '已切换预设'); await refreshState(); } catch (e) { toast(e.message, true); } }
async function addMemoryNote() {
  const inp = document.getElementById('mem-text'), tag = document.getElementById('mem-tag').value;
  if (!inp.value.trim()) return;
  try { await api('/api/memory', { method: 'POST', body: JSON.stringify({ op: 'add', text: inp.value.trim(), tag }) }); inp.value = ''; await refreshState(); } catch (e) { toast(e.message, true); }
}
async function deleteMemoryNote(id) { try { await api('/api/memory', { method: 'POST', body: JSON.stringify({ op: 'delete', id }) }); await refreshState(); } catch {} }
async function addWaypoint() {
  const name = document.getElementById('wp-name').value.trim();
  if (!name) return;
  try {
    await api('/api/waypoints', { method: 'POST', body: JSON.stringify({ op: 'add', name, x: Number(document.getElementById('wp-x').value || 0), y: Number(document.getElementById('wp-y').value || 64), z: Number(document.getElementById('wp-z').value || 0), dimension: document.getElementById('wp-dim').value }) });
    document.getElementById('wp-name').value = ''; toggleWpForm(); await refreshState();
  } catch (e) { toast(e.message, true); }
}
async function goWaypoint(name) { await api('/api/waypoints', { method: 'POST', body: JSON.stringify({ op: 'go', name }) }).catch(() => {}); }
async function deleteWaypoint(name) { await api('/api/waypoints', { method: 'POST', body: JSON.stringify({ op: 'delete', name }) }).catch(() => {}); await refreshState(); }
async function setCompanionMode(mode) { await botAction({ action: 'set_mode', target: mode }); }
async function setVoiceSfxMode(mode) { await api('/api/config', { method: 'POST', body: JSON.stringify({ voice_sfx_mode: mode }) }); toast('播报风格已更新'); await refreshState(); }
async function switchSkin(variant) { render3DSkin(variant); await api('/api/skin/switch', { method: 'POST', body: JSON.stringify({ variant }) }).catch(() => {}); }
async function setVisionMode(mode) { await api('/api/config', { method: 'POST', body: JSON.stringify({ vision_mode: mode }) }); toast('看屏模式已更新'); await refreshState(); }
async function setQuotaSaverMode(mode) { await api('/api/config', { method: 'POST', body: JSON.stringify({ quota_saver_mode: mode }) }); toast('省流策略已更新'); await refreshState(); }
async function applyDetectedLanPort() { if (!stateCache?.detected_lan_port) return; document.getElementById('cfg-bot-port').value = String(stateCache.detected_lan_port); await saveBotConfig(); }

async function saveV6BrainOptions() {
  try {
    await api('/api/config', {
      method: 'POST',
      body: JSON.stringify({
        agent_loop_enabled: document.getElementById('cfg-agent-loop').checked,
        agent_loop_max_steps: Number(document.getElementById('cfg-loop-steps').value || 3),
        voice_trigger_mode: document.getElementById('cfg-voice-trigger').value,
        wake_words: document.getElementById('cfg-wake-words').value.trim(),
        ptt_key: document.getElementById('cfg-ptt-key').value,
      }),
    });
    toast('闭环与语音触发设置已生效');
    await refreshState();
  } catch (e) { toast(e.message, true); }
}

async function saveBrainConfig() {
  try {
    await api('/api/config', {
      method: 'POST',
      body: JSON.stringify({
        model: document.getElementById('cfg-model').value,
        effort: document.getElementById('cfg-effort').value,
        proactive_interval_sec: Number(document.getElementById('cfg-interval').value),
        persona: document.getElementById('cfg-persona').value,
        voice: document.getElementById('cfg-voice').value,
        proactive_enabled: document.getElementById('cfg-proactive').checked,
        local_event_chatter: document.getElementById('cfg-local-chatter').checked,
      }),
    });
    toast('大脑与声线已保存'); await refreshState();
  } catch (e) { toast(e.message, true); }
}

async function saveFallbackConfig() {
  const providers = {};
  document.querySelectorAll('.fb-row').forEach((row) => {
    const k = row.dataset.fb;
    providers[k] = { enabled: row.querySelector('.fb-en').checked, base_url: row.querySelector('.fb-url').value.trim(), model: row.querySelector('.fb-model').value.trim(), api_key: row.querySelector('.fb-key').value.trim() };
  });
  try { await api('/api/config', { method: 'POST', body: JSON.stringify({ fallback_enabled: document.getElementById('cfg-fb-enabled').checked, fallback_providers: providers }) }); toast('备用 API 已保存'); await refreshState(); }
  catch (e) { toast(e.message, true); }
}

async function testFallback(key) {
  const row = document.querySelector(`.fb-row[data-fb="${CSS.escape(key)}"]`);
  if (!row) return;
  try {
    const out = await api('/api/fallback/test', { method: 'POST', body: JSON.stringify({ provider: key, base_url: row.querySelector('.fb-url').value.trim(), model: row.querySelector('.fb-model').value.trim(), api_key: row.querySelector('.fb-key').value.trim() }) });
    fbResults[key] = out;
    toast(out.ok ? `${key} 测速 ${out.latency_ms}ms` : `${key} 失败：${out.error}`, !out.ok);
    if (stateCache?.config) renderFallbackList(stateCache.config);
  } catch (e) { toast(e.message, true); }
}

async function saveBotConfig() {
  try {
    await api('/api/config', {
      method: 'POST',
      body: JSON.stringify({
        bot_host: document.getElementById('cfg-bot-host').value.trim(),
        bot_port: Number(document.getElementById('cfg-bot-port').value || 25565),
        bot_username: document.getElementById('cfg-bot-user').value.trim() || 'Xiaoyi',
        bot_owner: document.getElementById('cfg-bot-owner').value.trim(),
        bot_bridge_mode: document.getElementById('cfg-bot-bridge').value,
        bot_bridge_port: Number(document.getElementById('cfg-bot-bridge-port').value || 25566),
        survival_reflexes: document.getElementById('cfg-survival-reflexes').checked,
        auto_corpse_run: document.getElementById('cfg-auto-corpse-run').checked,
        bot_guard_enabled: document.getElementById('cfg-bot-guard').checked,
        bot_auto_torch: document.getElementById('cfg-bot-torch').checked,
        bot_auto_sleep: document.getElementById('cfg-bot-sleep').checked,
        bot_auto_eat: document.getElementById('cfg-bot-eat').checked,
        bot_chat_reply: document.getElementById('cfg-bot-chat').checked,
        cpm_emotes_enabled: document.getElementById('cfg-cpm-emotes').checked,
        hud_enabled: document.getElementById('cfg-hud-enabled').checked,
        open_panel_on_start: document.getElementById('cfg-open-panel').checked,
        start_muted: document.getElementById('cfg-start-muted').checked,
      }),
    });
    toast('联机与守护开关已保存'); await refreshState();
  } catch (e) { toast(e.message, true); }
}

async function setupComponent(kind) {
  try { const out = await api(`/api/setup/${kind}`, { method: 'POST', body: '{}' }); toast(out.message || '安装完成'); await refreshState(); }
  catch (e) { toast(e.message, true); }
}

// ==================== Delegated Events & Safe Image Fallback ====================

function initDelegatedEvents() {
  // Replace missing MC pixel icons cleanly without inline JS attributes
  document.addEventListener('error', (e) => {
    const img = e.target;
    if (img && img.tagName === 'IMG' && img.classList.contains('mc-px-icon')) {
      const span = document.createElement('span');
      span.className = 'inv-fallback-txt';
      span.textContent = img.dataset.fallback || '?';
      img.replaceWith(span);
    }
  }, true);

  document.addEventListener('click', (e) => {
    const bpBtn = e.target.closest('[data-bp-id][data-bp-source]');
    if (bpBtn) { selectBlueprint(bpBtn.dataset.bpSource, bpBtn.dataset.bpId); return; }
    const fbBtn = e.target.closest('[data-fb-test]');
    if (fbBtn) { testFallback(fbBtn.dataset.fbTest); return; }
    const wpDel = e.target.closest('[data-wp-del]');
    if (wpDel) { e.stopPropagation(); deleteWaypoint(wpDel.dataset.wpDel); return; }
    const wpGo = e.target.closest('[data-wp-go]');
    if (wpGo) { goWaypoint(wpGo.dataset.wpGo); return; }
    const memDel = e.target.closest('[data-mem-del]');
    if (memDel) { deleteMemoryNote(memDel.dataset.memDel); return; }
    const craftBtn = e.target.closest('[data-craft-id]');
    if (craftBtn) { botAction({ action: 'recursive_craft', target: craftBtn.dataset.craftId, count: 1 }); }
  });
}

// ==================== Boot ====================

(async () => {
  const params = new URLSearchParams(location.search);
  const qTheme = params.get('theme');
  let initialTheme = 'slate';
  if (VALID_THEMES.has(qTheme)) initialTheme = qTheme;
  else {
    try {
      const saved = localStorage.getItem('mc_agy_theme');
      if (VALID_THEMES.has(saved)) initialTheme = saved;
    } catch {}
  }
  setTheme(initialTheme, false);

  initDelegatedEvents();
  initStageDrag();
  initLayerHoverAndDrop();
  document.getElementById('btn-autospin')?.classList.toggle('active', rigState.autoSpin);
  render3DSkin('mint_3d');

  const reqTab = params.get('tab');
  if (reqTab) switchTab(reqTab);
  const reqDeck = params.get('deck');
  if (reqDeck) switchDeckTab(reqDeck);

  try { itemsZh = await api('/api/items_zh'); } catch {}
  await refreshState();
  setInterval(refreshState, 1800);
})();
