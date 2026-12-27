/* =====================================================================
   晓伊 · Atelier Companion v7.0 Client
   Zero-CDN · Airi × Modrinth · WebGL skinview3d · Three.js Textured POV
   SSE Live Streaming · Skin Wardrobe · Ctrl+K Command Palette
   ===================================================================== */

let stateCache = null;
let itemsZh = {};
let skinsCatalog = [];
let currentSkinVariant = 'mint_3d';
let formHydrated = false;
let fbResults = {};
let currentInvTab = 'backpack';
let currentActiveTab = 'overview';
let currentLogFilter = 'ALL';
let cachedLogLines = [];

let lastChatSig = '';
let lastTaskSig = '';
let lastWpSig = '';
let lastMemSig = '';
let lastJournalSig = '';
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

// WebGL Instance (reused — never recreate per tab!)
let skinViewer = null;
let useWebglSkin = false;
let skinHeadCanvas = null;
let skinHeadDataUrl = '';
let skinHeadUrlLoaded = '';

// Xaero-Style 2D Terrain Map state
let mapTimer = null;
let lastMapSnap = null;
let mapZoom = 1;
let mapTrail = [];
let mapPing = null; // { x, z, at }
let mapEventsBound = false;

// SSE + Streaming state
let sseSource = null;
let streamingBubbleText = '';
let stageBubbleTimer = null;
let paletteIndex = 0;
let paletteMatches = [];

const VALID_THEMES = new Set(['slate', 'sakura', 'nebula', 'mint']);
const VALID_TABS = new Set(['overview', 'bag', 'builder', 'settings']);
const MODE_ZH = {
  follow: '陪玩跟随',
  free: '自由活动',
  guard: '护卫模式',
  base_keeper: '基地管家',
  miner: '矿洞搭子',
  builder: '建筑助手',
};
const ACTION_ZH = {
  mine: '挖掘方块',
  recursive_craft: '补做工具',
  craft: '合成物品',
  smelt: '熔炼材料',
  chop: '砍树',
  lumber: '森林砍树',
  farm: '打理农田',
  breed_animals: '喂养动物',
  farm_and_breed: '种田喂畜',
  scan_chests: '扫描箱子',
  sort_chests: '分类理箱',
  deposit: '存放物资',
  recover_items: '跑尸捡包',
  enchant_item: '附魔装备',
  brew_potion: '酿造药水',
  elytra_follow: '鞘翅跟飞',
  clear_mobs: '清理怪物',
  follow: '跟上你',
  come: '过来找你',
  tp: '传送到身边',
  stop: '停下休息',
  go_home: '回基地',
  goto_waypoint: '前往地标',
  sleep: '找床睡觉',
  fish: '去钓鱼',
  torch: '插火把',
  tunnel: '挖矿道',
};
const DIM_LABELS = {
  overworld: '主世界', 'minecraft:overworld': '主世界',
  nether: '下界', the_nether: '下界', 'minecraft:the_nether': '下界',
  end: '末地', the_end: '末地', 'minecraft:the_end': '末地',
};
const POSE_STATE = { pose: 'idle', autoSpin: false, revertTimer: null };

// ==================== Core Utilities ====================

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
}

function svgIcon(id, cls = 'ic xs') {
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
  if (!res.ok) throw new Error((data && (data.error || data.message)) || `HTTP ${res.status}`);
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

function mcIconHtml(rawName, cls = 'mc-ico') {
  const key = stripMcNs(rawName);
  if (!key) return '';
  if (key === 'shield') return `<svg class="slot-shield-ic" aria-hidden="true"><use href="#i-shield"/></svg>`;
  return `<img class="${cls}" src="/api/mc-icon/${encodeURIComponent(key)}.png" alt="" loading="lazy" onerror="this.style.display='none';if(this.nextElementSibling)this.nextElementSibling.classList.remove('hidden');" />`;
}

// ==================== Theme & Navigation ====================

function setTheme(theme, persist = true) {
  let t = VALID_THEMES.has(theme) ? theme : 'slate';
  if (t === 'mint') t = 'slate';
  document.documentElement.setAttribute('data-theme', t);
  document.querySelectorAll('.theme-btn').forEach((b) => b.classList.toggle('active', b.dataset.themeSet === t));
  if (persist) {
    try { localStorage.setItem('mc_agy_theme', t); } catch {}
    api('/api/config', { method: 'POST', body: JSON.stringify({ panel_theme: t }) }).catch(() => {});
  }
}

function switchTab(tab) {
  const target = VALID_TABS.has(tab) ? tab : 'overview';
  currentActiveTab = target;
  document.querySelectorAll('.nav-tab').forEach((b) => b.classList.toggle('active', b.dataset.tab === target));
  document.querySelectorAll('.tab-pane').forEach((p) => p.classList.toggle('active', p.id === `tab-${target}`));

  if (target === 'overview') resizeSkinViewer();
  if (target === 'bag') {
    bindMapEvents();
    startMapLoop();
    renderRadarCanvas();
  } else {
    stopMapLoop();
  }
  if (target === 'builder' && !schCatalogLoaded) loadSchematics(false);
  if (target === 'settings') loadLogs();
}

function switchInvTab(tab) {
  currentInvTab = tab;
  document.querySelectorAll('[data-invtab]').forEach((b) => b.classList.toggle('active', b.dataset.invtab === tab));
  document.getElementById('inv-pane-backpack')?.classList.toggle('hidden', tab !== 'backpack');
  document.getElementById('inv-pane-chests')?.classList.toggle('hidden', tab !== 'chests');
  document.getElementById('inv-pane-craft')?.classList.toggle('hidden', tab !== 'craft');
}

// ==================== WebGL skinview3d Hero Stage ====================

function findSkinMeta(variant) {
  const v = String(variant || 'mint_3d');
  return skinsCatalog.find((s) => s.id === v) || {
    id: v,
    label: v === 'starry_3d' ? '星穹魔女' : v === 'sakura_3d' ? '樱猫卫衣' : '青柠学院',
    model: 'slim',
    url: v === 'starry_3d' ? '/api/assets/xiaoyi_starry_slim.png' : v === 'sakura_3d' ? '/api/assets/xiaoyi_sakura_slim.png' : '/api/assets/xiaoyi_slim.png',
  };
}

function applySkinPose(pose) {
  if (!skinViewer || !window.skinview3d) return;
  const S = window.skinview3d;
  if (pose === 'walk') {
    skinViewer.animation = new S.WalkingAnimation();
    skinViewer.animation.speed = 0.85;
  } else if (pose === 'run') {
    skinViewer.animation = new S.RunningAnimation();
    skinViewer.animation.speed = 0.9;
  } else if (pose === 'wave') {
    skinViewer.animation = new S.WaveAnimation();
  } else {
    skinViewer.animation = new S.IdleAnimation();
  }
}

function resizeSkinViewer() {
  if (!skinViewer) return;
  const vp = document.getElementById('stage-viewport');
  if (!vp) return;
  const w = Math.max(240, Math.floor(vp.clientWidth || 360));
  const h = Math.max(260, Math.floor(vp.clientHeight || 390));
  skinViewer.setSize(w, h);
}

function initOrUpdateSkinViewer(variant) {
  const canvas = document.getElementById('skin3d-canvas');
  if (!canvas || !window.skinview3d) return;
  const meta = findSkinMeta(variant);
  try {
    if (!skinViewer) {
      const vp = document.getElementById('stage-viewport');
      skinViewer = new window.skinview3d.SkinViewer({
        canvas,
        width: Math.max(260, vp?.clientWidth || 360),
        height: Math.max(280, vp?.clientHeight || 390),
        skin: meta.url,
        model: meta.model === 'default' ? 'default' : 'slim',
      });
      skinViewer.fov = 38;
      skinViewer.zoom = 0.66;
      skinViewer.autoRotate = POSE_STATE.autoSpin;
      skinViewer.autoRotateSpeed = 0.45;
      skinViewer.controls.enableZoom = false;
      skinViewer.controls.enablePan = false;
      if (skinViewer.camera?.position) {
        skinViewer.camera.position.set(-16, 4, 62);
        skinViewer.camera.lookAt(0, -1, 0);
      }
      if (skinViewer.globalLight) skinViewer.globalLight.intensity = 2.7;
      if (skinViewer.cameraLight) skinViewer.cameraLight.intensity = 0.95;
      applySkinPose(POSE_STATE.pose);
      useWebglSkin = true;
      window.addEventListener('resize', resizeSkinViewer);
    } else {
      skinViewer.loadSkin(meta.url, { model: meta.model === 'default' ? 'default' : 'slim' });
    }
    const lbl = document.getElementById('stage-variant-label');
    if (lbl) lbl.textContent = meta.label;
    ensureSkinHeadCache(meta.url);
  } catch (err) {
    console.warn('[SkinViewer] fallback:', err);
    useWebglSkin = false;
  }
}

function ensureSkinHeadCache(url) {
  if (!url || url === skinHeadUrlLoaded) return;
  const img = new Image();
  img.crossOrigin = 'anonymous';
  img.onload = () => {
    const c = document.createElement('canvas');
    c.width = 32; c.height = 32;
    const ctx = c.getContext('2d');
    if (!ctx) return;
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(img, 8, 8, 8, 8, 2, 2, 28, 28);
    ctx.drawImage(img, 40, 8, 8, 8, 0, 0, 32, 32);
    skinHeadCanvas = c;
    skinHeadDataUrl = c.toDataURL('image/png');
    skinHeadUrlLoaded = url;
    document.querySelectorAll('.chat-avatar-px').forEach((el) => { el.src = skinHeadDataUrl; });
    if (currentActiveTab === 'bag') renderRadarCanvas();
  };
  img.src = url;
}

function showStageBubble(text, ms = 3200) {
  const el = document.getElementById('stage-bubble');
  if (!el) return;
  el.textContent = text;
  el.classList.remove('hidden');
  clearTimeout(stageBubbleTimer);
  stageBubbleTimer = setTimeout(() => el.classList.add('hidden'), ms);
}

function setStagePose(pose, transientMs = 0) {
  POSE_STATE.pose = pose;
  document.querySelectorAll('.pose-pill').forEach((b) => b.classList.toggle('active', b.dataset.pose === pose));
  if (useWebglSkin) applySkinPose(pose);
  clearTimeout(POSE_STATE.revertTimer);
  if (transientMs > 0) {
    POSE_STATE.revertTimer = setTimeout(() => setStagePose('idle'), transientMs);
  }
}

function toggleAutoSpin() {
  POSE_STATE.autoSpin = !POSE_STATE.autoSpin;
  document.getElementById('btn-autospin')?.classList.toggle('active', POSE_STATE.autoSpin);
  if (skinViewer) skinViewer.autoRotate = POSE_STATE.autoSpin;
}

function bindStageClick() {
  const vp = document.getElementById('stage-viewport');
  if (!vp) return;
  let downX = 0, downY = 0;
  vp.addEventListener('pointerdown', (e) => { downX = e.clientX; downY = e.clientY; });
  vp.addEventListener('pointerup', (e) => {
    if (Math.hypot(e.clientX - downX, e.clientY - downY) < 6) {
      setStagePose('wave', 2400);
      const quips = ['嘿嘿，叫我干嘛呀～', '随时准备出发啦！', '摸摸头会更聪明哦 ✨', '我在听着呢，快说吧！'];
      showStageBubble(quips[Math.floor(Math.random() * quips.length)], 2600);
    }
  });
}

// ==================== Skin Wardrobe Modal ====================

function drawSkinCardThumb(canvas, url) {
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  const img = new Image();
  img.crossOrigin = 'anonymous';
  img.onload = () => {
    ctx.imageSmoothingEnabled = false;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    // Crisp Minecraft head base (8,8,8,8) + hat overlay (40,8,8,8)
    ctx.drawImage(img, 8, 8, 8, 8, 4, 4, 56, 56);
    ctx.drawImage(img, 40, 8, 8, 8, 0, 0, 64, 64);
  };
  img.src = url;
}

async function openSkinWardrobe() {
  document.getElementById('skin-wardrobe-modal')?.classList.remove('hidden');
  try {
    const out = await api('/api/skin/list');
    if (Array.isArray(out.skins)) skinsCatalog = out.skins;
  } catch {}
  renderSkinWardrobe();
}

function closeSkinWardrobe() {
  document.getElementById('skin-wardrobe-modal')?.classList.add('hidden');
}

function renderSkinWardrobe() {
  const grid = document.getElementById('wardrobe-grid');
  if (!grid) return;
  grid.innerHTML = skinsCatalog.map((s) => {
    const active = s.id === currentSkinVariant ? ' active' : '';
    const delBtn = s.builtin ? '' : `<button class="skin-del-btn" title="删除自定义皮肤" onclick="event.stopPropagation();deleteCustomSkin('${esc(s.id)}')">${svgIcon('i-cross', 'ic xs')}</button>`;
    return `
      <div class="skin-card${active}" onclick="switchSkin('${esc(s.id)}')">
        ${delBtn}
        <div class="skin-card-thumb"><canvas width="64" height="64" data-skin-url="${esc(s.url)}"></canvas></div>
        <strong>${esc(s.label)}</strong>
        <small>${esc(s.subtitle || (s.model === 'slim' ? 'Slim' : 'Classic'))}</small>
      </div>`;
  }).join('');
  grid.querySelectorAll('canvas[data-skin-url]').forEach((c) => drawSkinCardThumb(c, c.dataset.skinUrl));
}

async function switchSkin(variant) {
  try {
    const out = await api('/api/skin/switch', { method: 'POST', body: JSON.stringify({ variant }) });
    currentSkinVariant = variant;
    initOrUpdateSkinViewer(variant);
    renderSkinWardrobe();
    showStageBubble(`换上新衣服「${findSkinMeta(variant).label}」啦 ✨`, 2400);
    toast(out.message || '已切换皮肤');
  } catch (e) {
    toast(e.message, true);
  }
}

function uploadCustomSkin(file) {
  if (!file) return;
  const reader = new FileReader();
  reader.onload = async () => {
    try {
      const name = String(file.name || 'custom').replace(/\.png$/i, '').slice(0, 24) || 'custom';
      const out = await api('/api/skin/upload', {
        method: 'POST',
        body: JSON.stringify({ name, data_b64: String(reader.result || ''), model: 'slim' }),
      });
      if (Array.isArray(out.skins)) skinsCatalog = out.skins;
      if (out.skin?.id) await switchSkin(out.skin.id);
      toast(out.message || '皮肤导入成功');
    } catch (e) {
      toast(e.message, true);
    }
  };
  reader.readAsDataURL(file);
}

async function fetchMojangSkin() {
  const input = document.getElementById('mojang-skin-input');
  const username = (input?.value || '').trim();
  if (!username) return toast('请输入 MC 正版用户名', true);
  try {
    toast('正在拉取正版皮肤…');
    const out = await api('/api/skin/fetch', { method: 'POST', body: JSON.stringify({ username }) });
    if (Array.isArray(out.skins)) skinsCatalog = out.skins;
    if (input) input.value = '';
    if (out.skin?.id) await switchSkin(out.skin.id);
    toast(out.message || '已拉取正版皮肤');
  } catch (e) {
    toast(e.message, true);
  }
}

async function deleteCustomSkin(skinId) {
  try {
    const out = await api('/api/skin/delete', { method: 'POST', body: JSON.stringify({ id: skinId }) });
    if (Array.isArray(out.skins)) skinsCatalog = out.skins;
    if (currentSkinVariant === skinId) {
      currentSkinVariant = 'mint_3d';
      initOrUpdateSkinViewer('mint_3d');
    }
    renderSkinWardrobe();
    toast(out.message || '已删除');
  } catch (e) {
    toast(e.message, true);
  }
}

// ==================== Xaero-Style Interactive 2D Pixel Terrain Map ====================

const BLOCK_MAP_COLORS = {
  grass_block: [108, 174, 72],
  grass: [108, 174, 72],
  moss_block: [96, 138, 56],
  podzol: [112, 76, 44],
  mycelium: [114, 98, 118],
  dirt: [134, 96, 67],
  coarse_dirt: [118, 84, 58],
  dirt_path: [168, 138, 82],
  farmland: [98, 66, 38],
  wheat: [204, 176, 68],
  hay_block: [188, 154, 48],
  sand: [222, 206, 152],
  red_sand: [192, 102, 38],
  sandstone: [212, 196, 144],
  gravel: [132, 128, 128],
  stone: [128, 128, 132],
  granite: [149, 103, 85],
  diorite: [186, 186, 188],
  andesite: [136, 138, 140],
  cobblestone: [114, 114, 118],
  mossy_cobblestone: [98, 122, 86],
  stone_bricks: [122, 122, 128],
  bricks: [152, 92, 78],
  deepslate: [72, 74, 82],
  cobbled_deepslate: [68, 70, 76],
  bedrock: [74, 74, 78],
  obsidian: [34, 24, 54],
  water: [56, 126, 224],
  flowing_water: [62, 134, 232],
  ice: [146, 188, 244],
  packed_ice: [132, 176, 242],
  snow_block: [236, 244, 250],
  lava: [232, 96, 28],
  oak_leaves: [78, 148, 48],
  spruce_leaves: [58, 104, 64],
  birch_leaves: [112, 156, 72],
  jungle_leaves: [64, 150, 42],
  acacia_leaves: [104, 146, 52],
  dark_oak_leaves: [56, 112, 42],
  cherry_leaves: [242, 174, 202],
  pale_oak_leaves: [158, 164, 156],
  oak_log: [112, 84, 52],
  spruce_log: [62, 40, 20],
  birch_log: [212, 208, 198],
  cherry_log: [128, 78, 86],
  oak_planks: [162, 130, 78],
  spruce_planks: [114, 84, 48],
  birch_planks: [192, 175, 121],
  cherry_planks: [224, 176, 170],
  dark_oak_planks: [66, 43, 20],
  chest: [176, 122, 48],
  barrel: [134, 98, 60],
  crafting_table: [148, 104, 62],
  furnace: [110, 110, 114],
  bookshelf: [142, 104, 64],
  glass: [194, 224, 240],
  glowstone: [236, 204, 102],
  netherrack: [116, 48, 48],
  soul_sand: [82, 62, 50],
  basalt: [80, 82, 88],
  blackstone: [46, 44, 52],
  end_stone: [222, 222, 158],
  sculk: [14, 42, 54],
  sculk_catalyst: [20, 62, 74],
  sculk_shrieker: [18, 56, 68],
  white_wool: [232, 236, 240],
  red_wool: [178, 52, 46],
};

function getMapBlockRgb(name) {
  const n = String(name || '').toLowerCase();
  if (BLOCK_MAP_COLORS[n]) return BLOCK_MAP_COLORS[n];
  if (n.includes('cherry')) return [242, 174, 202];
  if (n.includes('leaves')) return [78, 148, 48];
  if (n.includes('water')) return [56, 126, 224];
  if (n.includes('lava')) return [232, 96, 28];
  if (n.includes('plank') || n.includes('fence') || n.includes('slab') || n.includes('stair')) return [158, 124, 74];
  if (n.includes('log') || n.includes('wood')) return [106, 78, 48];
  if (n.includes('sand')) return [220, 204, 150];
  if (n.includes('snow') || n.includes('ice')) return [228, 238, 248];
  if (n.includes('deepslate')) return [70, 72, 80];
  if (n.includes('stone') || n.includes('brick') || n.includes('ore')) return [124, 126, 130];
  if (n.includes('wool') || n.includes('bed')) return [224, 224, 230];
  if (n.includes('sculk')) return [16, 48, 60];
  return [112, 118, 128];
}

function setMapZoom(z) {
  mapZoom = z === 1.5 ? 1.5 : 1;
  document.querySelectorAll('[data-mapzoom]').forEach((b) => b.classList.toggle('active', Number(b.dataset.mapzoom) === mapZoom));
  renderRadarCanvas();
}

function startMapLoop() {
  stopMapLoop();
  pollMapOnce();
  mapTimer = setInterval(pollMapOnce, 2200);
}

function stopMapLoop() {
  if (mapTimer) { clearInterval(mapTimer); mapTimer = null; }
}

async function pollMapOnce() {
  if (currentActiveTab !== 'bag') return;
  try {
    const out = await api('/api/bot/pov');
    if (out && out.ok && out.pov) {
      lastMapSnap = out.pov;
      if (out.pov.pos) {
        const { x, z } = out.pov.pos;
        const prev = mapTrail[mapTrail.length - 1];
        if (!prev || Math.hypot(x - prev.x, z - prev.z) >= 0.8) {
          mapTrail.push({ x, z });
          if (mapTrail.length > 24) mapTrail.shift();
        }
      }
      renderRadarCanvas();
    }
  } catch {}
}

function bindMapEvents() {
  if (mapEventsBound) return;
  const canvas = document.getElementById('radar-canvas');
  if (!canvas) return;
  mapEventsBound = true;
  canvas.addEventListener('click', (e) => {
    const snap = lastMapSnap;
    const basePos = snap?.pos || stateCache?.bot_state?.pos;
    if (!basePos) return toast('晓伊还没进入游戏，暂时无法点地图移动', true);
    const rect = canvas.getBoundingClientRect();
    const radius = Number(snap?.mapRadius || 18);
    const viewSpan = (radius * 2 + 1) / mapZoom;
    const nx = (e.clientX - rect.left) / rect.width - 0.5;
    const ny = (e.clientY - rect.top) / rect.height - 0.5;
    const dx = Math.round(nx * viewSpan);
    const dz = Math.round(ny * viewSpan);
    const wx = Math.round(basePos.x + dx);
    const wz = Math.round(basePos.z + dz);
    let wy = Math.round(basePos.y);
    if (Array.isArray(snap?.surfaceMap)) {
      const hit = snap.surfaceMap.find((c) => c[0] === dx && c[1] === dz);
      if (hit) wy = Math.round(basePos.y + hit[2] + 1);
    }
    mapPing = { x: wx, z: wz, at: Date.now() };
    renderRadarCanvas();
    toast(`正在让晓伊前往 (${wx}, ${wy}, ${wz})…`);
    botAction({ action: 'goto', x: wx, y: wy, z: wz });
  });
}

// ==================== Ctrl+K Command Palette ====================

function buildPaletteItems() {
  return [
    { group: '行动技能', label: '传送到我身边', hint: 'tp', run: () => botAction({ action: 'tp' }) },
    { group: '行动技能', label: '跟我来', hint: 'follow', run: () => botAction({ action: 'follow' }) },
    { group: '行动技能', label: '停下休息', hint: 'stop', run: () => botAction({ action: 'stop' }) },
    { group: '行动技能', label: '护卫开关', hint: 'guard', run: () => botAction({ action: 'guard' }) },
    { group: '行动技能', label: '自由陪伴活动', hint: '自主捡物 / 收熟麦', run: () => setCompanionMode('free') },
    { group: '行动技能', label: '清怪战神', hint: '扫描 18 格敌对生物', run: () => botAction({ action: 'clear_mobs', range: 18 }) },
    { group: '行动技能', label: '砍树并自动补种树苗', hint: 'lumber', run: () => botAction({ action: 'lumber', count: 4, seek_forest: true }) },
    { group: '行动技能', label: '智能分类整理箱子', hint: 'sort_chests', run: () => botAction({ action: 'sort_chests' }) },
    { group: '行动技能', label: '种田并喂养动物', hint: 'farm_and_breed', run: () => botAction({ action: 'farm_and_breed' }) },
    { group: '行动技能', label: '跑尸捡回掉落物', hint: 'recover_items', run: () => botAction({ action: 'recover_items' }) },
    { group: '行动技能', label: '自动附魔装备', hint: 'enchant', run: () => botAction({ action: 'enchant_item', tier: 2 }) },
    { group: '行动技能', label: '酿造抗火药水', hint: 'brew', run: () => botAction({ action: 'brew_potion', potion: 'fire_resistance' }) },
    { group: '行动技能', label: '鞘翅滑翔跟随', hint: 'elytra', run: () => botAction({ action: 'elytra_follow' }) },
    { group: '行动技能', label: '扫描周围箱子', hint: 'scan_chests', run: () => botAction({ action: 'scan_chests' }) },
    { group: '行动技能', label: '换上最优护甲武器', hint: 'equip_best', run: () => botAction({ action: 'equip_best' }) },
    { group: '行动技能', label: '设当前位置为家', hint: 'set_home', run: () => botAction({ action: 'set_home' }) },
    { group: '行动技能', label: '返回基地', hint: 'go_home', run: () => botAction({ action: 'go_home' }) },
    { group: '页面与工具', label: '打开晓伊的衣橱（换肤 / 上传）', hint: 'Skins', run: () => openSkinWardrobe() },
    { group: '页面与工具', label: '打开实时地形地图与背包', hint: 'Tab', run: () => switchTab('bag') },
    { group: '页面与工具', label: '打开蓝图建造', hint: 'Tab', run: () => switchTab('builder') },
    { group: '页面与工具', label: '打开设置', hint: 'Tab', run: () => switchTab('settings') },
    { group: '页面与工具', label: '让晓伊看一眼屏幕', hint: 'Alt+C', run: () => sendCmd('look_now') },
    { group: '页面与工具', label: '切换麦克风静音', hint: 'Alt+V', run: () => sendCmd('toggle_mic') },
    { group: '页面与工具', label: '重置对话记忆', hint: 'Reset', run: () => sendCmd('reset_session') },
    { group: '外观主题', label: '切换主题：曜黑工作台', hint: 'Slate', run: () => setTheme('slate') },
    { group: '外观主题', label: '切换主题：樱雾奶白', hint: 'Sakura', run: () => setTheme('sakura') },
    { group: '外观主题', label: '切换主题：星夜曜紫', hint: 'Nebula', run: () => setTheme('nebula') },
    ...skinsCatalog.map((s) => ({ group: '快速换肤', label: `换肤：${s.label}`, hint: s.subtitle || 'Skin', run: () => switchSkin(s.id) })),
  ];
}

function openCmdPalette() {
  const modal = document.getElementById('cmd-palette-modal');
  const input = document.getElementById('cmd-palette-input');
  if (!modal || !input) return;
  modal.classList.remove('hidden');
  input.value = '';
  paletteIndex = 0;
  renderCmdPalette();
  setTimeout(() => input.focus(), 10);
}

function closeCmdPalette() {
  document.getElementById('cmd-palette-modal')?.classList.add('hidden');
}

function renderCmdPalette() {
  const list = document.getElementById('cmd-palette-list');
  const q = (document.getElementById('cmd-palette-input')?.value || '').trim().toLowerCase();
  if (!list) return;
  const all = buildPaletteItems();
  paletteMatches = q
    ? all.filter((it) => `${it.label} ${it.hint} ${it.group}`.toLowerCase().includes(q))
    : all;
  if (paletteIndex >= paletteMatches.length) paletteIndex = 0;
  if (!paletteMatches.length) {
    list.innerHTML = `<div class="empty-tip">没有匹配的指令</div>`;
    return;
  }
  list.innerHTML = paletteMatches.map((it, idx) => `
    <button class="pal-item${idx === paletteIndex ? ' selected' : ''}" onclick="execPaletteItem(${idx})">
      <span>${esc(it.label)}</span>
      <small>${esc(it.group)}</small>
    </button>`).join('');
}

function execPaletteItem(idx) {
  const it = paletteMatches[idx];
  closeCmdPalette();
  if (it && typeof it.run === 'function') it.run();
}

function handlePaletteKey(e) {
  if (e.key === 'ArrowDown') {
    e.preventDefault();
    paletteIndex = (paletteIndex + 1) % Math.max(1, paletteMatches.length);
    renderCmdPalette();
  } else if (e.key === 'ArrowUp') {
    e.preventDefault();
    paletteIndex = (paletteIndex - 1 + Math.max(1, paletteMatches.length)) % Math.max(1, paletteMatches.length);
    renderCmdPalette();
  } else if (e.key === 'Enter') {
    e.preventDefault();
    execPaletteItem(paletteIndex);
  } else if (e.key === 'Escape') {
    closeCmdPalette();
  }
}

// ==================== SSE Live Events & Waveform ====================

function updateWaveform(mic = 0, tts = 0, speaking = false, awake = false) {
  const meter = document.getElementById('wave-meter');
  if (!meter) return;
  const lvl = speaking ? tts : mic;
  meter.classList.toggle('live', lvl > 0.04 || awake || speaking);
  const bars = meter.querySelectorAll('i');
  const now = Date.now() / 120;
  bars.forEach((b, i) => {
    const wave = 0.55 + 0.45 * Math.sin(now + i * 1.1);
    const center = 1 - Math.abs(i - 3) * 0.16;
    const h = Math.max(4, Math.min(16, Math.round(4 + lvl * 14 * wave * center)));
    b.style.height = `${h}px`;
  });
}

function connectSSE() {
  if (sseSource) { try { sseSource.close(); } catch {} }
  try {
    sseSource = new EventSource('/api/events');
    sseSource.addEventListener('chat_delta', (e) => {
      try {
        const d = JSON.parse(e.data);
        if (d.text) {
          streamingBubbleText = String(d.text);
          renderStreamingBubble(streamingBubbleText);
        }
      } catch {}
    });
    sseSource.addEventListener('chat_final', () => {
      streamingBubbleText = '';
      document.getElementById('streaming-msg-el')?.remove();
      refreshState();
    });
    sseSource.addEventListener('loop_step', (e) => {
      try { renderLoopStatus(JSON.parse(e.data)); } catch {}
    });
    sseSource.addEventListener('audio_level', (e) => {
      try {
        const d = JSON.parse(e.data);
        updateWaveform(Number(d.mic || 0), Number(d.tts || 0), Boolean(d.speaking), Boolean(d.awake));
      } catch {}
    });
    sseSource.onerror = () => {
      try { sseSource.close(); } catch {}
      sseSource = null;
      setTimeout(connectSSE, 4000);
    };
  } catch {}
}

function renderStreamingBubble(txt) {
  const feed = document.getElementById('chat-feed');
  if (!feed) return;
  feed.querySelector('.chat-empty')?.remove();
  let el = document.getElementById('streaming-msg-el');
  if (!el) {
    el = document.createElement('div');
    el.id = 'streaming-msg-el';
    el.className = 'chat-msg assistant streaming';
    const av = skinHeadDataUrl || '/api/assets/avatar.png';
    el.innerHTML = `<div class="chat-row"><img class="chat-avatar-px" src="${esc(av)}" alt="晓伊" /><div class="chat-body-col"><div class="chat-meta">晓伊 · 正在输入</div><div class="chat-bubble"></div></div></div>`;
    feed.appendChild(el);
  }
  const b = el.querySelector('.chat-bubble');
  if (b) b.textContent = txt;
  feed.scrollTop = feed.scrollHeight;
}

function renderLoopStatus(loop) {
  const el = document.getElementById('agent-loop-trace');
  if (!el) return;
  const trace = Array.isArray(loop?.trace) ? loop.trace : [];
  if (!trace.length || (trace.length === 1 && trace[0].ok && !loop.active)) {
    el.classList.add('hidden');
    return;
  }
  const sig = JSON.stringify(trace) + String(loop?.active);
  if (sig === lastLoopSig) return;
  lastLoopSig = sig;
  const readable = trace.map((t) => `${ACTION_ZH[t.action] || t.action}${t.ok ? ' ✓' : '（换办法中…）'}`).join(' → ');
  el.textContent = readable;
  el.classList.remove('hidden');
}

// ==================== Renderers ====================

function renderChat(history) {
  const feed = document.getElementById('chat-feed');
  if (!feed) return;
  const arr = Array.isArray(history) ? history : [];
  const sig = arr.length ? `${arr.length}:${arr[arr.length - 1].time}:${arr[arr.length - 1].text?.slice(0, 20)}` : 'empty';
  if (sig === lastChatSig) return;
  lastChatSig = sig;
  if (!arr.length) {
    feed.innerHTML = `<div class="chat-empty"><strong>嗨～ 晓伊在这儿呢</strong><span>双击桌面启动后直接开聊，或按 <kbd>Ctrl+K</kbd> 唤起全部技能</span></div>`;
    return;
  }
  const avSrc = skinHeadDataUrl || '/api/assets/avatar.png';
  feed.innerHTML = arr.map((m) => {
    const role = m.role === 'user' ? 'user' : 'assistant';
    const meta = [m.speaker || (role === 'user' ? '你' : '晓伊'), m.time || ''].filter(Boolean).join(' · ');
    if (role === 'assistant') {
      return `<div class="chat-msg assistant"><div class="chat-row"><img class="chat-avatar-px" src="${esc(avSrc)}" alt="晓伊" /><div class="chat-body-col"><div class="chat-meta">${esc(meta)}</div><div class="chat-bubble">${esc(m.text)}</div></div></div></div>`;
    }
    return `<div class="chat-msg user"><div class="chat-meta">${esc(meta)}</div><div class="chat-bubble">${esc(m.text)}</div></div>`;
  }).join('');
  feed.scrollTop = feed.scrollHeight;
}

function renderHotbar(inv, connected) {
  const hb = document.getElementById('hotbar-strip');
  if (!hb) return;
  const items = Array.isArray(inv) ? inv : [];
  const hot = new Array(9).fill(null);
  items.forEach((it) => {
    if (!it) return;
    const slot = Number(it.slot);
    if (slot >= 36 && slot <= 44) hot[slot - 36] = it;
    else if (slot >= 0 && slot <= 8 && !hot[slot]) hot[slot] = it;
  });
  // Fallback sequential display if server returned flat list without slot numbers
  if (hot.every((x) => !x) && items.length) {
    items.slice(0, 9).forEach((it, idx) => { hot[idx] = it; });
  }
  hb.innerHTML = hot.map((it) => {
    if (!it) return `<div class="inv-slot"></div>`;
    const name = stripMcNs(it.name || it.id);
    const zh = zhItemName(name, it.displayName);
    const cnt = Number(it.count || 1);
    return `
      <div class="inv-slot filled" title="${esc(zh)} ×${cnt}">
        ${mcIconHtml(name)}
        <span class="slot-txt hidden">${esc(zh.slice(0, 3))}</span>
        ${cnt > 1 ? `<span class="slot-cnt mono">${cnt}</span>` : ''}
      </div>`;
  }).join('');
  const badge = document.getElementById('inv-count');
  if (badge) badge.textContent = connected ? `${items.length}/36` : '离线';
}

function renderBackpack(botState, saveSummary) {
  const connected = Boolean(botState?.connected);
  const saveEl = document.getElementById('save-overview');
  const bpEl = document.getElementById('backpack-section');
  if (saveEl) {
    if (!connected && saveSummary?.world_name) {
      saveEl.classList.remove('hidden');
      saveEl.innerHTML = `
        <div class="save-stat"><span>当前存档</span><strong>${esc(saveSummary.world_name)}</strong></div>
        <div class="save-stat"><span>位置</span><strong class="mono">${esc(saveSummary.player_pos || '--')}</strong></div>
        <div class="save-stat"><span>物品栏</span><strong class="mono">${esc(saveSummary.inv_count || 0)} 格</strong></div>`;
    } else {
      saveEl.classList.add('hidden');
    }
  }
  if (!bpEl) return;
  const inv = Array.isArray(botState?.inventory) ? botState.inventory : [];
  const eq = botState?.equipment || {};
  const eqDefs = [
    ['helmet', '头盔', eq.helmet || eq.head],
    ['chestplate', '胸甲', eq.chestplate || eq.torso],
    ['leggings', '护腿', eq.leggings || eq.legs],
    ['boots', '靴子', eq.boots || eq.feet],
    ['offhand', '副手', eq.offhand || eq['off-hand']],
    ['mainhand', '主手', eq.mainhand || eq.hand],
  ];
  const eqEl = document.getElementById('equip-strip');
  if (eqEl) {
    eqEl.innerHTML = eqDefs.map(([k, lbl, item]) => {
      const nm = item ? stripMcNs(item.name || item.id || item) : '';
      return `<div class="eq-slot" title="${esc(nm ? zhItemName(nm) : lbl)}">${nm ? mcIconHtml(nm) : svgIcon(k === 'leggings' ? 'i-legs' : k === 'offhand' ? 'i-shield' : k === 'mainhand' ? 'i-sword' : `i-${k}`, 'ic sm')}<span>${esc(lbl)}</span></div>`;
    }).join('');
  }
  const grid = document.getElementById('inv-grid');
  if (grid) {
    const cells = new Array(36).fill(null);
    inv.slice(0, 36).forEach((it, idx) => { cells[idx] = it; });
    grid.innerHTML = cells.map((it) => {
      if (!it) return `<div class="inv-slot"></div>`;
      const name = stripMcNs(it.name || it.id);
      const cnt = Number(it.count || 1);
      return `<div class="inv-slot filled" title="${esc(zhItemName(name))} ×${cnt}">${mcIconHtml(name)}${cnt > 1 ? `<span class="slot-cnt mono">${cnt}</span>` : ''}</div>`;
    }).join('');
  }
}

function renderChestsAndCraft(chests, suggestions) {
  const cLbl = document.getElementById('lbl-inv-chests');
  const crLbl = document.getElementById('lbl-inv-craft');
  if (cLbl) cLbl.textContent = `箱子 (${(chests || []).length})`;
  if (crLbl) crLbl.textContent = `可合成 (${(suggestions || []).length})`;

  const cSig = JSON.stringify((chests || []).slice(0, 12).map((c) => [c.key, (c.items || []).length]));
  if (cSig !== lastChestSig) {
    lastChestSig = cSig;
    const grid = document.getElementById('shared-chests-grid');
    if (grid) {
      grid.innerHTML = (chests || []).length
        ? chests.slice(0, 20).map((c) => `<div class="chest-card"><span>${esc(c.label || '箱子')} <small class="mono">(${c.x},${c.y},${c.z})</small></span><span class="mono">${(c.items || []).length} 种</span></div>`).join('')
        : `<div class="empty-tip">尚未扫描周围共享箱子。</div>`;
    }
  }
  const crSig = JSON.stringify((suggestions || []).map((s) => s.id || s.name));
  if (crSig !== lastCraftSig) {
    lastCraftSig = crSig;
    const list = document.getElementById('craft-list');
    if (list) {
      list.innerHTML = (suggestions || []).length
        ? suggestions.map((s) => `<div class="craft-card"><span>${esc(zhItemName(s.item || s.id, s.label))}</span><button class="btn xs primary-soft" onclick="botAction({action:'recursive_craft',target:'${esc(s.item || s.id)}',count:1})">合成</button></div>`).join('')
        : `<div class="empty-tip">连接后自动计算可合成推荐。</div>`;
    }
  }
}

function renderJournal(entries) {
  const arr = Array.isArray(entries) ? entries : [];
  const sig = arr.length ? `${arr.length}:${arr[0].id}` : 'empty';
  if (sig === lastJournalSig) return;
  lastJournalSig = sig;
  const el = document.getElementById('journal-list');
  if (!el) return;
  el.innerHTML = arr.length
    ? arr.slice(0, 20).map((j) => `<div class="journal-item"><strong>${esc(j.title)}</strong>${j.detail ? `<small>${esc(j.detail)}</small>` : ''}</div>`).join('')
    : `<div class="empty-tip">你们一起的冒险里程碑会自动记在这里～</div>`;
}

function renderWaypointsAndMemory(wps, notes) {
  const wpSig = JSON.stringify((wps || []).map((w) => [w.name, w.x, w.y, w.z]));
  if (wpSig !== lastWpSig) {
    lastWpSig = wpSig;
    const el = document.getElementById('waypoints-list');
    if (el) {
      el.innerHTML = (wps || []).length
        ? wps.map((w) => `<div class="list-item"><span><strong>${esc(w.name)}</strong> <small class="mono">${Math.round(w.x)},${Math.round(w.y)},${Math.round(w.z)} ${esc(DIM_LABELS[w.dimension] || '')}</small></span><span class="btn-group tight"><button class="btn xs" onclick="gotoWaypoint('${esc(w.name)}')">去</button><button class="btn xs ghost" onclick="deleteWaypoint('${esc(w.name)}')">删</button></span></div>`).join('')
        : `<div class="empty-tip">暂无传送点。</div>`;
    }
  }
  const mSig = JSON.stringify((notes || []).map((n) => n.id));
  if (mSig !== lastMemSig) {
    lastMemSig = mSig;
    const el = document.getElementById('memory-list');
    if (el) {
      el.innerHTML = (notes || []).length
        ? notes.map((n) => `<div class="list-item"><span>[${esc(n.tag || '记忆')}] ${esc(n.text)}</span><button class="btn xs ghost" onclick="deleteMemoryNote('${esc(n.id)}')">删</button></div>`).join('')
        : `<div class="empty-tip">还没有记忆便签。</div>`;
    }
  }
}

function renderTaskSteps(botState) {
  const steps = Array.isArray(botState?.taskSteps) ? botState.taskSteps : Array.isArray(botState?.plan_steps) ? botState.plan_steps : [];
  const taskName = botState?.activeTask?.name || '';
  const sumEl = document.getElementById('task-summary');
  if (sumEl) sumEl.textContent = taskName ? `正在执行：${taskName}` : '当前空闲 · 等待指令';
  const sig = JSON.stringify(steps) + taskName;
  if (sig === lastTaskSig) return;
  lastTaskSig = sig;
  const el = document.getElementById('task-steps');
  if (!el) return;
  el.innerHTML = steps.length
    ? steps.map((s) => `<div class="plan-step ${esc(s.status || 'pending')}"><span>${s.status === 'done' ? '✓' : s.status === 'active' ? '●' : '○'}</span><span>${esc(s.title || s.text || s.action || '')}</span></div>`).join('')
    : `<div class="empty-tip">暂无执行中的多步任务。</div>`;
}

function renderRadarCanvas() {
  const canvas = document.getElementById('radar-canvas');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  const W = canvas.width, H = canvas.height;
  const cx = W / 2, cy = H / 2;
  ctx.clearRect(0, 0, W, H);

  const snap = lastMapSnap;
  const botPos = snap?.pos || stateCache?.bot_state?.pos || null;
  const radius = Number(snap?.mapRadius || 18);
  const viewSpan = (radius * 2 + 1) / mapZoom;
  const cellPx = W / viewSpan;
  const hud = document.getElementById('map-coord-hud');
  const pill = document.getElementById('radar-range-pill');
  if (pill) pill.textContent = `${Math.round(viewSpan)}×${Math.round(viewSpan)}`;
  if (hud) hud.textContent = botPos ? `${Math.round(botPos.x)}, ${Math.round(botPos.y)}, ${Math.round(botPos.z)}` : '离线地图';

  // Background
  ctx.fillStyle = '#141c27';
  ctx.fillRect(0, 0, W, H);

  // Xaero-style top-down pixel terrain with NW elevation hill-shading
  const surface = Array.isArray(snap?.surfaceMap) ? snap.surfaceMap : [];
  if (surface.length) {
    const elev = new Map();
    for (let i = 0; i < surface.length; i++) {
      const [dx, dz, ry] = surface[i];
      elev.set(`${dx},${dz}`, ry);
    }
    for (let i = 0; i < surface.length; i++) {
      const [dx, dz, ry, name] = surface[i];
      const sx = cx + (dx - 0.5) * cellPx;
      const sy = cy + (dz - 0.5) * cellPx;
      if (sx + cellPx < 0 || sx > W || sy + cellPx < 0 || sy > H) continue;
      const rgb = getMapBlockRgb(name);
      const yN = elev.has(`${dx},${dz - 1}`) ? elev.get(`${dx},${dz - 1}`) : ry;
      const yW = elev.has(`${dx - 1},${dz}`) ? elev.get(`${dx - 1},${dz}`) : ry;
      const slope = (ry - yN) * 0.11 + (ry - yW) * 0.09;
      let shade = Math.max(0.72, Math.min(1.24, 1.0 + slope));
      if (name === 'water' || name === 'flowing_water') shade = Math.max(0.84, Math.min(1.1, 0.94 + ry * 0.03));
      const r = Math.max(0, Math.min(255, Math.round(rgb[0] * shade)));
      const g = Math.max(0, Math.min(255, Math.round(rgb[1] * shade)));
      const b = Math.max(0, Math.min(255, Math.round(rgb[2] * shade)));
      ctx.fillStyle = `rgb(${r},${g},${b})`;
      ctx.fillRect(Math.floor(sx), Math.floor(sy), Math.ceil(cellPx) + 0.5, Math.ceil(cellPx) + 0.5);
    }
    // Subtle 8-block tactical chunk grid overlay
    ctx.strokeStyle = 'rgba(255,255,255,0.08)';
    ctx.lineWidth = 1;
    for (let g = -24; g <= 24; g += 8) {
      const gx = cx + g * cellPx;
      const gy = cy + g * cellPx;
      ctx.beginPath(); ctx.moveTo(gx, 0); ctx.lineTo(gx, H); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(0, gy); ctx.lineTo(W, gy); ctx.stroke();
    }
  } else {
    // Offline/empty subtle tactical grid
    ctx.strokeStyle = 'rgba(148,163,184,0.14)';
    ctx.lineWidth = 1;
    for (let i = 1; i < 6; i++) {
      const p = (W / 6) * i;
      ctx.beginPath(); ctx.moveTo(p, 0); ctx.lineTo(p, H); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(0, p); ctx.lineTo(W, p); ctx.stroke();
    }
    ctx.strokeStyle = 'rgba(148,163,184,0.22)';
    ctx.beginPath(); ctx.arc(cx, cy, W * 0.24, 0, Math.PI * 2); ctx.stroke();
    ctx.beginPath(); ctx.arc(cx, cy, W * 0.42, 0, Math.PI * 2); ctx.stroke();
  }

  // Breadcrumb trail
  if (botPos && mapTrail.length > 1) {
    ctx.strokeStyle = 'rgba(54, 211, 153, 0.72)';
    ctx.lineWidth = 2;
    ctx.beginPath();
    mapTrail.forEach((pt, idx) => {
      const tx = cx + (pt.x - botPos.x) * cellPx;
      const ty = cy + (pt.z - botPos.z) * cellPx;
      if (idx === 0) ctx.moveTo(tx, ty);
      else ctx.lineTo(tx, ty);
    });
    ctx.stroke();
  }

  // Directional view cone along bot yaw (MC yaw=0 faces +Z south)
  if (snap && typeof snap.yaw === 'number') {
    const yaw = snap.yaw;
    const fx = -Math.sin(yaw);
    const fz = Math.cos(yaw);
    const ang = Math.atan2(fz, fx);
    const grad = ctx.createRadialGradient(cx, cy, 4, cx, cy, cellPx * 7);
    grad.addColorStop(0, 'rgba(54, 211, 153, 0.34)');
    grad.addColorStop(1, 'rgba(54, 211, 153, 0.0)');
    ctx.fillStyle = grad;
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.arc(cx, cy, cellPx * 7, ang - 0.5, ang + 0.5);
    ctx.closePath();
    ctx.fill();
  }

  // Shared chests & waypoints
  if (botPos) {
    (stateCache?.shared_chests || []).forEach((c) => {
      const px = cx + (Number(c.x) - botPos.x) * cellPx;
      const py = cy + (Number(c.z) - botPos.z) * cellPx;
      if (px < 6 || px > W - 6 || py < 6 || py > H - 6) return;
      ctx.fillStyle = '#fbbf24';
      ctx.strokeStyle = '#0f172a';
      ctx.lineWidth = 1.5;
      ctx.fillRect(px - 3.5, py - 3.5, 7, 7);
      ctx.strokeRect(px - 3.5, py - 3.5, 7, 7);
    });
    (stateCache?.waypoints || []).forEach((w) => {
      const px = cx + (Number(w.x) - botPos.x) * cellPx;
      const py = cy + (Number(w.z) - botPos.z) * cellPx;
      if (px < 8 || px > W - 8 || py < 8 || py > H - 8) return;
      ctx.fillStyle = '#a78bfa';
      ctx.strokeStyle = '#0f172a';
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(px, py - 5); ctx.lineTo(px + 4.5, py); ctx.lineTo(px, py + 5); ctx.lineTo(px - 4.5, py);
      ctx.closePath(); ctx.fill(); ctx.stroke();
    });
  }

  // Entities (prefer live map entities, fallback to stateCache.bot_state.nearbyEntities)
  const ents = Array.isArray(snap?.entities) && snap.entities.length
    ? snap.entities
    : (Array.isArray(stateCache?.bot_state?.nearbyEntities) ? stateCache.bot_state.nearbyEntities : []);
  ents.forEach((e) => {
    const px = cx + Number(e.dx || 0) * cellPx;
    const py = cy + Number(e.dz || 0) * cellPx;
    if (px < 5 || px > W - 5 || py < 5 || py > H - 5) return;
    const col = e.kind === 'owner' ? '#38bdf8' : e.kind === 'hostile' ? '#f87171' : e.kind === 'warden' ? '#c084fc' : e.kind === 'villager' ? '#34d399' : '#fbbf24';
    ctx.fillStyle = col;
    ctx.strokeStyle = 'rgba(10,14,22,0.92)';
    ctx.lineWidth = 1.8;
    const r = e.kind === 'owner' ? 5.2 : e.kind === 'warden' ? 5.5 : 4.2;
    ctx.beginPath(); ctx.arc(px, py, r, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
  });

  // Click-to-walk ping ring
  if (mapPing && botPos && Date.now() - mapPing.at < 3000) {
    const px = cx + (mapPing.x - botPos.x) * cellPx;
    const py = cy + (mapPing.z - botPos.z) * cellPx;
    ctx.strokeStyle = '#36d399';
    ctx.lineWidth = 2;
    ctx.beginPath(); ctx.arc(px, py, 8, 0, Math.PI * 2); ctx.stroke();
  }

  // Center marker: Xiaoyi's actual crisp pixelated skin head!
  ctx.imageSmoothingEnabled = false;
  if (skinHeadCanvas) {
    ctx.fillStyle = 'rgba(10,14,22,0.9)';
    ctx.fillRect(cx - 10, cy - 10, 20, 20);
    ctx.drawImage(skinHeadCanvas, cx - 8.5, cy - 8.5, 17, 17);
    ctx.strokeStyle = '#36d399';
    ctx.lineWidth = 1.5;
    ctx.strokeRect(cx - 9.5, cy - 9.5, 19, 19);
  } else {
    ctx.fillStyle = '#36d399';
    ctx.strokeStyle = '#0f172a';
    ctx.lineWidth = 2;
    ctx.beginPath(); ctx.arc(cx, cy, 5.5, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
  }
}

function renderDiagnostics(st) {
  const sig = JSON.stringify([st.env, st.context_stats, st.quota_stats]);
  if (sig === lastDiagSig) return;
  lastDiagSig = sig;
  const env = st.env || {};
  const ctxS = st.context_stats || {};
  const diag = document.getElementById('diag-grid');
  if (diag) {
    const cards = [
      ['主脑引擎', env.agy_ok ? '已就绪' : '异常'],
      ['麦克风', env.mic_ready ? '就绪' : '未就绪'],
      ['原版贴图', env.mc_icons?.ready ? `${env.mc_icons.item_count} 图标` : '默认'],
      ['ViaProxy', env.viaproxy?.installed ? '已安装' : '未安装'],
    ];
    diag.innerHTML = cards.map(([k, v]) => `<div class="diag-card"><strong>${esc(k)}</strong><span>${esc(v)}</span></div>`).join('');
  }
  const cSub = document.getElementById('ctx-status-sub');
  const cBar = document.getElementById('ctx-prog-bar');
  const tc = Number(ctxS.turn_count || 0), mt = Number(ctxS.max_turns || 36);
  if (cSub) cSub.textContent = `上下文：${tc} / ${mt} 轮 · 已压缩 ${ctxS.compaction_count || 0} 次`;
  if (cBar) cBar.style.width = `${Math.min(100, Math.round((tc / Math.max(1, mt)) * 100))}%`;
}

function hydrateForms(cfg) {
  if (!cfg || formHydrated) return;
  formHydrated = true;
  const setVal = (id, val) => { const el = document.getElementById(id); if (el && val !== undefined) el.value = val; };
  const setChk = (id, val) => { const el = document.getElementById(id); if (el) el.checked = Boolean(val); };

  setVal('cfg-model', cfg.model || 'gemini-helium');
  setVal('cfg-effort', cfg.effort || 'medium');
  setVal('cfg-interval', String(cfg.proactive_interval_sec || 20));
  setVal('cfg-persona', cfg.persona || 'lively');
  setVal('cfg-voice', cfg.voice || 'zh-CN-XiaoyiNeural');
  setVal('cfg-vsfx-select', cfg.voice_sfx_mode || 'edge_tts');
  setVal('cfg-vision-select', cfg.vision_mode || 'smart');
  setVal('cfg-qsaver-select', cfg.quota_saver_mode || 'balanced');
  setVal('cfg-voice-trigger', cfg.voice_trigger_mode || 'continuous');
  setVal('cfg-ptt-key', cfg.ptt_key || 'ralt');
  setVal('cfg-wake-words', cfg.wake_words || '晓伊,小伊,小艺,xiaoyi');
  setVal('cfg-loop-steps', String(cfg.agent_loop_max_steps || 3));
  const lLbl = document.getElementById('lbl-loop-steps');
  if (lLbl) lLbl.textContent = String(cfg.agent_loop_max_steps || 3);

  setChk('cfg-agent-loop', cfg.agent_loop_enabled !== false);
  setChk('cfg-proactive', cfg.proactive_enabled);
  setChk('cfg-autonomous-life', cfg.autonomous_life !== false);
  setChk('cfg-auto-corpse-run', cfg.auto_corpse_run);
  setChk('cfg-local-chatter', cfg.local_event_chatter);
  setChk('cfg-survival-reflexes', cfg.survival_reflexes);
  setChk('cfg-bot-guard', cfg.bot_guard_enabled);
  setChk('cfg-bot-torch', cfg.bot_auto_torch);
  setChk('cfg-bot-sleep', cfg.bot_auto_sleep);
  setChk('cfg-bot-eat', cfg.bot_auto_eat);
  setChk('cfg-bot-chat', cfg.bot_chat_reply);
  setChk('cfg-cpm-emotes', cfg.cpm_emotes_enabled);
  setChk('cfg-hud-enabled', cfg.hud_enabled);
  setChk('cfg-open-panel', cfg.open_panel_on_start);
  setChk('cfg-start-muted', cfg.start_muted);
  setChk('cfg-fb-enabled', cfg.fallback_enabled);

  setVal('cfg-bot-host', cfg.bot_host || '127.0.0.1');
  setVal('cfg-bot-port', String(cfg.bot_port || 25565));
  setVal('cfg-bot-user', cfg.bot_username || 'Xiaoyi');
  setVal('cfg-bot-owner', cfg.bot_owner || '');
  setVal('cfg-bot-bridge', cfg.bot_bridge_mode || 'viaproxy');
  setVal('cfg-bot-bridge-port', String(cfg.bot_bridge_port || 25566));
  renderFallbackList(cfg.fallback_providers || {});
}

function renderFallbackList(providers) {
  const el = document.getElementById('fallback-list');
  if (!el) return;
  el.innerHTML = Object.entries(providers).map(([key, p]) => `
    <div class="fb-row">
      <label class="toggle-switch"><input type="checkbox" data-fb-en="${esc(key)}" ${p.enabled ? 'checked' : ''} /><span class="toggle-track"><span class="toggle-thumb"></span></span><span class="toggle-text">${esc(p.label || key)}</span></label>
      <input type="text" data-fb-url="${esc(key)}" value="${esc(p.base_url || '')}" placeholder="Base URL" />
      <input type="text" data-fb-model="${esc(key)}" value="${esc(p.model || '')}" placeholder="模型名" />
      <input type="password" data-fb-key="${esc(key)}" placeholder="${p.has_key ? '已存密钥（留空保留）' : 'API Key'}" />
      <button class="btn xs" onclick="testFallback('${esc(key)}')">测速</button>
    </div>`).join('');
}

// ==================== Main State Sync ====================

async function refreshState() {
  try {
    const st = await api('/api/state');
    stateCache = st;
    if (Array.isArray(st.skins) && st.skins.length) skinsCatalog = st.skins;

    const cfg = st.config || {};
    if (cfg.skin_variant && cfg.skin_variant !== currentSkinVariant) {
      currentSkinVariant = cfg.skin_variant;
      initOrUpdateSkinViewer(currentSkinVariant);
    } else if (!skinViewer) {
      currentSkinVariant = cfg.skin_variant || 'mint_3d';
      initOrUpdateSkinViewer(currentSkinVariant);
    }

    const bot = st.bot_state || {};
    const connected = Boolean(bot.connected);

    // Topbar status
    document.getElementById('top-live-dot')?.classList.toggle('online', connected);
    const tsEl = document.getElementById('top-status-text');
    if (tsEl) tsEl.textContent = connected ? '在线陪玩' : (st.listening ? '听声待命' : '待机');

    const btnConn = document.getElementById('btn-bot-connect');
    const lblConn = document.getElementById('lbl-bot-connect');
    if (btnConn && lblConn) {
      btnConn.classList.toggle('primary', !connected);
      btnConn.classList.toggle('danger-soft', connected);
      lblConn.textContent = connected ? '断开伙伴' : '连接伙伴';
    }
    const btnMic = document.getElementById('btn-mic');
    const lblMic = document.getElementById('lbl-mic');
    if (btnMic && lblMic) {
      btnMic.classList.toggle('accent-soft', Boolean(st.listening));
      lblMic.textContent = st.listening ? '收音中' : '开麦';
    }

    // Vitals
    const hp = Number(bot.health ?? 0);
    const food = Number(bot.food ?? 0);
    const hpBar = document.getElementById('bar-hp');
    const fdBar = document.getElementById('bar-food');
    if (hpBar) hpBar.style.width = `${connected ? Math.min(100, Math.round(hp * 5)) : 0}%`;
    if (fdBar) fdBar.style.width = `${connected ? Math.min(100, Math.round(food * 5)) : 0}%`;
    document.getElementById('val-hp').textContent = connected ? `${Math.round(hp)}/20` : '--';
    document.getElementById('val-food').textContent = connected ? `${Math.round(food)}/20` : '--';
    document.getElementById('meta-pos').textContent = connected && bot.pos ? `${Math.round(bot.pos.x)}, ${Math.round(bot.pos.y)}, ${Math.round(bot.pos.z)}` : '未进入游戏';
    document.getElementById('meta-dist').textContent = connected && bot.ownerDistance != null ? `${Number(bot.ownerDistance).toFixed(1)}m` : '--';
    const tod = Number(bot.timeOfDay ?? -1);
    document.getElementById('meta-time').textContent = !connected ? '--' : (tod >= 12541 && tod <= 23458 ? '夜晚' : '白天');

    // Mode highlights + Stage badge & Brain chip
    document.getElementById('btn-guard')?.classList.toggle('active', Boolean(cfg.bot_guard_enabled));
    document.getElementById('btn-mode-free')?.classList.toggle('active', st.companion_mode === 'free');
    document.getElementById('btn-mode-follow')?.classList.toggle('active', st.companion_mode === 'follow');
    document.querySelectorAll('.scene-pill').forEach((b) => b.classList.toggle('active', b.dataset.preset === st.active_preset));
    const modeLbl = document.getElementById('stage-mode-label');
    if (modeLbl) modeLbl.textContent = MODE_ZH[st.companion_mode] || '陪玩跟随';
    const brainChip = document.getElementById('home-brain-chip');
    if (brainChip) brainChip.textContent = `${st.model_label || 'Helium'} · ${st.effort_label || '均衡'}`;

    // LAN hint
    const lanEl = document.getElementById('lan-detect-pill');
    if (lanEl) lanEl.textContent = st.detected_lan_port ? `检测到端口 ${st.detected_lan_port}（点击填入）` : '等待局域网端口…';
    const vpEl = document.getElementById('vp-status-line');
    if (vpEl) vpEl.textContent = st.env?.viaproxy?.installed ? 'ViaProxy 已就绪' : 'ViaProxy 未安装';
    const biliBadge = document.getElementById('bili-cookie-badge');
    if (biliBadge) biliBadge.textContent = cfg.has_bilibili_cookie ? '已保存 Cookie' : '未配置 Cookie';

    // Reflex stats
    const rs = bot.reflex_stats || {};
    const rsEl = document.getElementById('reflex-stats-pill');
    if (rsEl) rsEl.textContent = `避险：水${rs.mlgSaves || 0} / 爆${rs.creeperDodges || 0} / 深暗${rs.deepDarkAvoids || 0}`;

    // Build progress
    const bld = bot.builder || {};
    const progBar = document.getElementById('bld-prog-bar');
    const progPct = Number(bld.progressPct || 0);
    if (progBar) progBar.style.width = `${progPct}%`;
    document.getElementById('bld-prog-pct').textContent = `${progPct}%`;
    document.getElementById('bld-prog-text').textContent = bld.status === 'building' ? `施工中：${bld.name || ''}` : '等待开始施工';
    document.getElementById('build-state-pill').textContent = bld.status === 'building' ? '施工中' : '空闲';

    // Render sections
    renderHotbar(bot.inventory, connected);
    renderBackpack(bot, st.save_summary);
    renderChestsAndCraft(st.shared_chests, st.craft_suggestions);
    renderChat(st.chat_history);
    renderTaskSteps(bot);
    renderLoopStatus(st.agent_loop);
    renderJournal(st.journal);
    renderWaypointsAndMemory(st.waypoints, st.memory_notes);
    renderDiagnostics(st);
    if (currentActiveTab === 'bag') renderRadarCanvas();
    hydrateForms(cfg);
  } catch {}
}

// ==================== Actions & API Calls ====================

async function sendCmd(cmd) {
  try {
    const out = await api('/api/command', { method: 'POST', body: JSON.stringify({ cmd }) });
    if (out.message) toast(out.message);
    refreshState();
  } catch (e) { toast(e.message, true); }
}

async function sendChatInput() {
  const input = document.getElementById('chat-input');
  const text = (input?.value || '').trim();
  if (!text) return;
  input.value = '';
  try {
    await api('/api/command', { method: 'POST', body: JSON.stringify({ cmd: 'chat', text }) });
    refreshState();
  } catch (e) { toast(e.message, true); }
}

function sendQuickPrompt(text) {
  const input = document.getElementById('chat-input');
  if (input) input.value = text;
  sendChatInput();
}

async function toggleBotConnect() {
  const connected = Boolean(stateCache?.bot_state?.connected);
  try {
    const out = await api(connected ? '/api/bot/disconnect' : '/api/bot/connect', { method: 'POST', body: JSON.stringify({}) });
    toast(out.message || (connected ? '已断开伙伴' : '正在连接伙伴…'));
    refreshState();
  } catch (e) { toast(e.message, true); }
}

async function botAction(payload) {
  try {
    const out = await api('/api/bot/action', { method: 'POST', body: JSON.stringify(payload) });
    if (out.message) toast(out.message);
    if (payload.action === 'follow' || payload.action === 'come') setStagePose('walk', 2000);
    refreshState();
  } catch (e) { toast(e.message, true); }
}

async function setCompanionMode(mode) {
  try {
    await api('/api/config', { method: 'POST', body: JSON.stringify({ companion_mode: mode }) });
    if (stateCache?.bot_state?.connected) {
      await api('/api/bot/action', { method: 'POST', body: JSON.stringify({ action: 'set_mode', mode }) });
    }
    toast(mode === 'free' ? '已开启自由陪伴模式' : `已切换至 ${mode}`);
    refreshState();
  } catch (e) { toast(e.message, true); }
}

async function runWorkflow(workflow, label) {
  try {
    toast(`已启动：${label}`);
    await api('/api/bot/action', { method: 'POST', body: JSON.stringify({ action: 'workflow', target: workflow }) });
  } catch (e) { toast(e.message, true); }
}

async function applyPreset(presetId) {
  try {
    const out = await api('/api/preset', { method: 'POST', body: JSON.stringify({ preset: presetId }) });
    toast(out.message || '已切换场景预设');
    formHydrated = false;
    refreshState();
  } catch (e) { toast(e.message, true); }
}

async function setVisionMode(val) {
  try { await api('/api/config', { method: 'POST', body: JSON.stringify({ vision_mode: val }) }); toast('已更新看屏模式'); } catch (e) { toast(e.message, true); }
}
async function setVoiceSfxMode(val) {
  try { await api('/api/config', { method: 'POST', body: JSON.stringify({ voice_sfx_mode: val }) }); toast('已更新播报风格'); } catch (e) { toast(e.message, true); }
}
async function setQuotaSaverMode(val) {
  try { await api('/api/config', { method: 'POST', body: JSON.stringify({ quota_saver_mode: val }) }); toast('已更新省流策略'); } catch (e) { toast(e.message, true); }
}

async function saveV6BrainOptions() {
  try {
    const body = {
      agent_loop_enabled: Boolean(document.getElementById('cfg-agent-loop')?.checked),
      agent_loop_max_steps: Number(document.getElementById('cfg-loop-steps')?.value || 3),
      voice_trigger_mode: document.getElementById('cfg-voice-trigger')?.value || 'continuous',
      ptt_key: document.getElementById('cfg-ptt-key')?.value || 'ralt',
      wake_words: document.getElementById('cfg-wake-words')?.value || '晓伊,小伊,小艺,xiaoyi',
    };
    await api('/api/config', { method: 'POST', body: JSON.stringify(body) });
    toast('语音与纠错设置已保存');
  } catch (e) { toast(e.message, true); }
}

async function saveBrainConfig() {
  try {
    const body = {
      model: document.getElementById('cfg-model')?.value,
      effort: document.getElementById('cfg-effort')?.value,
      proactive_interval_sec: Number(document.getElementById('cfg-interval')?.value || 20),
      persona: document.getElementById('cfg-persona')?.value,
      voice: document.getElementById('cfg-voice')?.value,
      proactive_enabled: Boolean(document.getElementById('cfg-proactive')?.checked),
      auto_corpse_run: Boolean(document.getElementById('cfg-auto-corpse-run')?.checked),
      autonomous_life: Boolean(document.getElementById('cfg-autonomous-life')?.checked),
    };
    await api('/api/config', { method: 'POST', body: JSON.stringify(body) });
    toast('已保存性格与大脑设置');
  } catch (e) { toast(e.message, true); }
}

async function saveBotConfig() {
  try {
    const body = {
      bot_host: document.getElementById('cfg-bot-host')?.value,
      bot_port: Number(document.getElementById('cfg-bot-port')?.value || 25565),
      bot_username: document.getElementById('cfg-bot-user')?.value,
      bot_owner: document.getElementById('cfg-bot-owner')?.value,
      bot_bridge_mode: document.getElementById('cfg-bot-bridge')?.value,
      bot_bridge_port: Number(document.getElementById('cfg-bot-bridge-port')?.value || 25566),
      local_event_chatter: Boolean(document.getElementById('cfg-local-chatter')?.checked),
      survival_reflexes: Boolean(document.getElementById('cfg-survival-reflexes')?.checked),
      autonomous_life: Boolean(document.getElementById('cfg-autonomous-life')?.checked),
      bot_guard_enabled: Boolean(document.getElementById('cfg-bot-guard')?.checked),
      bot_auto_torch: Boolean(document.getElementById('cfg-bot-torch')?.checked),
      bot_auto_sleep: Boolean(document.getElementById('cfg-bot-sleep')?.checked),
      bot_auto_eat: Boolean(document.getElementById('cfg-bot-eat')?.checked),
      bot_chat_reply: Boolean(document.getElementById('cfg-bot-chat')?.checked),
      cpm_emotes_enabled: Boolean(document.getElementById('cfg-cpm-emotes')?.checked),
      hud_enabled: Boolean(document.getElementById('cfg-hud-enabled')?.checked),
      open_panel_on_start: Boolean(document.getElementById('cfg-open-panel')?.checked),
      start_muted: Boolean(document.getElementById('cfg-start-muted')?.checked),
    };
    await api('/api/config', { method: 'POST', body: JSON.stringify(body) });
    toast('已保存联机与开关配置');
  } catch (e) { toast(e.message, true); }
}

function applyDetectedLanPort() {
  const p = stateCache?.detected_lan_port;
  if (!p) return;
  const el = document.getElementById('cfg-bot-port');
  if (el) el.value = String(p);
  toast(`已填入端口 ${p}，记得点击保存`);
}

async function setupComponent(kind) {
  try {
    toast(`正在处理 ${kind}…`);
    const out = await api(`/api/setup/${kind}`, { method: 'POST', body: '{}' });
    toast(out.message || '操作完成');
  } catch (e) { toast(e.message, true); }
}

async function saveFallbackConfig() {
  const providers = {};
  document.querySelectorAll('[data-fb-en]').forEach((chk) => {
    const k = chk.dataset.fbEn;
    providers[k] = {
      enabled: chk.checked,
      base_url: document.querySelector(`[data-fb-url="${k}"]`)?.value || '',
      model: document.querySelector(`[data-fb-model="${k}"]`)?.value || '',
      api_key: document.querySelector(`[data-fb-key="${k}"]`)?.value || '',
    };
  });
  try {
    await api('/api/config', {
      method: 'POST',
      body: JSON.stringify({ fallback_enabled: Boolean(document.getElementById('cfg-fb-enabled')?.checked), fallback_providers: providers }),
    });
    toast('备用 API 设置已保存');
  } catch (e) { toast(e.message, true); }
}

async function testFallback(key) {
  try {
    const out = await api('/api/fallback/test', {
      method: 'POST',
      body: JSON.stringify({
        provider: key,
        base_url: document.querySelector(`[data-fb-url="${key}"]`)?.value || '',
        model: document.querySelector(`[data-fb-model="${key}"]`)?.value || '',
        api_key: document.querySelector(`[data-fb-key="${key}"]`)?.value || '',
      }),
    });
    toast(out.ok ? `${key} 延迟 ${out.latency_ms}ms` : `${key} 失败：${out.error}`, !out.ok);
  } catch (e) { toast(e.message, true); }
}

// Waypoints & Memory
function toggleWpForm() { document.getElementById('wp-add-form')?.classList.toggle('hidden'); }
async function addWaypoint() {
  try {
    await api('/api/waypoints', {
      method: 'POST',
      body: JSON.stringify({
        op: 'add',
        name: document.getElementById('wp-name')?.value,
        x: Number(document.getElementById('wp-x')?.value || 0),
        y: Number(document.getElementById('wp-y')?.value || 64),
        z: Number(document.getElementById('wp-z')?.value || 0),
        dimension: document.getElementById('wp-dim')?.value || 'overworld',
      }),
    });
    document.getElementById('wp-add-form')?.classList.add('hidden');
    refreshState();
  } catch (e) { toast(e.message, true); }
}
async function gotoWaypoint(name) {
  try { await api('/api/waypoints', { method: 'POST', body: JSON.stringify({ op: 'goto', name }) }); toast(`正在前往 ${name}`); } catch (e) { toast(e.message, true); }
}
async function deleteWaypoint(name) {
  try { await api('/api/waypoints', { method: 'POST', body: JSON.stringify({ op: 'delete', name }) }); refreshState(); } catch (e) { toast(e.message, true); }
}
async function addMemoryNote() {
  const input = document.getElementById('mem-text');
  const txt = (input?.value || '').trim();
  if (!txt) return;
  try {
    await api('/api/memory', { method: 'POST', body: JSON.stringify({ op: 'add', text: txt, tag: document.getElementById('mem-tag')?.value || '记忆' }) });
    input.value = '';
    refreshState();
  } catch (e) { toast(e.message, true); }
}
async function deleteMemoryNote(id) {
  try { await api('/api/memory', { method: 'POST', body: JSON.stringify({ op: 'delete', id }) }); refreshState(); } catch (e) { toast(e.message, true); }
}

// Logs
function setLogFilter(lvl) {
  currentLogFilter = lvl;
  document.querySelectorAll('.lf-btn').forEach((b) => b.classList.toggle('active', b.dataset.lvl === lvl));
  renderFilteredLogs();
}
async function loadLogs() {
  try {
    const out = await api('/api/logs?limit=150');
    cachedLogLines = Array.isArray(out.lines) ? out.lines : [];
    renderFilteredLogs();
  } catch {}
}
function renderFilteredLogs() {
  const box = document.getElementById('log-box');
  if (!box) return;
  const lines = currentLogFilter === 'ALL' ? cachedLogLines : cachedLogLines.filter((l) => l.includes(`[${currentLogFilter}]`) || l.includes(currentLogFilter));
  box.textContent = lines.length ? lines.join('\n') : '暂无匹配日志';
  box.scrollTop = box.scrollHeight;
}

// ==================== Blueprint Builder ====================

async function loadSchematics(notify) {
  try {
    const data = await api('/api/schematics');
    schCatalogLoaded = true;
    const renderList = (elId, items, source) => {
      const el = document.getElementById(elId);
      if (!el) return;
      el.innerHTML = (items || []).length
        ? items.map((it) => `<button class="bp-item" onclick="selectBlueprint('${source}','${esc(it.id)}')"><strong>${esc(it.name || it.id)}</strong><small>${esc(it.size_label || '')}</small></button>`).join('')
        : `<div class="empty-tip">暂无内容</div>`;
    };
    renderList('sch-files-list', data.files || [], 'file');
    renderList('sch-presets-list', data.presets || [], 'preset');
    if (notify) toast('已刷新蓝图列表');
  } catch (e) { toast(e.message, true); }
}

async function selectBlueprint(source, id, rot = 0) {
  try {
    const bp = await api('/api/schematics/inspect', { method: 'POST', body: JSON.stringify({ source, id, rotation: rot }) });
    currentBp = { ...bp, source, id, rotation: rot };
    document.getElementById('bp-title').textContent = bp.name || id;
    document.getElementById('bp-size-pill').textContent = `${bp.size?.x || 0} × ${bp.size?.y || 0} × ${bp.size?.z || 0}`;
    document.getElementById('bp-block-count').textContent = `${bp.total_blocks || 0} 块`;
    const slider = document.getElementById('layer-slider');
    if (slider) { slider.max = Math.max(0, (bp.size?.y || 1) - 1); slider.value = '0'; }
    renderBlueprintMaterials(bp.materials || []);
    loadBlueprintLayer(0);
  } catch (e) { toast(e.message, true); }
}

function renderBlueprintMaterials(mats) {
  const el = document.getElementById('bp-materials');
  if (!el) return;
  el.innerHTML = mats.slice(0, 28).map((m) => {
    const id = stripMcNs(m.id || m.name);
    return `<span class="mat-chip">${mcIconHtml(id)}<span>${esc(zhItemName(id, m.label))}</span><b class="mono">×${m.count}</b></span>`;
  }).join('');
}

async function loadBlueprintLayer(y) {
  if (!currentBp) return;
  document.getElementById('layer-label').textContent = `Y 层：${y} / ${Math.max(0, (currentBp.size?.y || 1) - 1)}`;
  try {
    const out = await api('/api/schematics/layer', {
      method: 'POST',
      body: JSON.stringify({ source: currentBp.source, id: currentBp.id, rotation: currentBp.rotation || 0, y: Number(y) }),
    });
    const canvas = document.getElementById('layer-canvas');
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    const cells = out.cells || [];
    const w = Math.max(1, Number(out.width || 1)), d = Math.max(1, Number(out.depth || 1));
    const cellSz = Math.min((canvas.width - 20) / w, (canvas.height - 20) / d);
    const ox = (canvas.width - w * cellSz) / 2, oy = (canvas.height - d * cellSz) / 2;
    cells.forEach((c) => {
      ctx.fillStyle = c.color || '#64748b';
      ctx.fillRect(ox + c.x * cellSz, oy + c.z * cellSz, Math.max(1, cellSz - 1), Math.max(1, cellSz - 1));
    });
  } catch {}
}

function onLayerSliderChange(val) {
  clearTimeout(layerTimer);
  layerTimer = setTimeout(() => loadBlueprintLayer(Number(val)), 60);
}
function setBpRotation(rot) {
  document.querySelectorAll('[data-rot]').forEach((b) => b.classList.toggle('active', Number(b.dataset.rot) === rot));
  if (currentBp) selectBlueprint(currentBp.source, currentBp.id, rot);
}

function uploadSchematicFile(file) {
  if (!file) return;
  const r = new FileReader();
  r.onload = async () => {
    try {
      const b64 = String(r.result || '').split(',')[1] || '';
      const out = await api('/api/schematics/upload', { method: 'POST', body: JSON.stringify({ filename: file.name, data_b64: b64 }) });
      toast(out.message || '投影已上传');
      loadSchematics(false);
    } catch (e) { toast(e.message, true); }
  };
  r.readAsDataURL(file);
}

async function generateAiBlueprint() {
  const input = document.getElementById('nl-arch-input');
  const desc = (input?.value || '').trim();
  if (!desc) return;
  try {
    toast('AI 正在生成蓝图…');
    const out = await api('/api/schematics/generate', { method: 'POST', body: JSON.stringify({ description: desc }) });
    loadSchematics(false);
    if (out.blueprint?.id) selectBlueprint('file', out.blueprint.id, 0);
  } catch (e) { toast(e.message, true); }
}

async function parseBilibiliBlueprint() {
  const url = (document.getElementById('bili-url-input')?.value || '').trim();
  if (!url) return;
  try {
    toast('正在解析 B 站教程…');
    const out = await api('/api/schematics/bilibili', { method: 'POST', body: JSON.stringify({ url }) });
    const res = document.getElementById('bili-result');
    if (res) { res.textContent = out.message || '解析完成'; res.classList.remove('hidden'); }
    if (out.blueprint?.id) selectBlueprint('file', out.blueprint.id, 0);
  } catch (e) { toast(e.message, true); }
}
async function saveBilibiliCookie() {
  const ck = (document.getElementById('bili-cookie-input')?.value || '').trim();
  if (!ck) return;
  try { await api('/api/config', { method: 'POST', body: JSON.stringify({ bilibili_cookie: ck }) }); toast('已保存 B站 Cookie'); refreshState(); } catch (e) { toast(e.message, true); }
}
async function clearBilibiliCookie() {
  try { await api('/api/config', { method: 'POST', body: JSON.stringify({ clear_bilibili_cookie: true }) }); toast('已清除 Cookie'); refreshState(); } catch (e) { toast(e.message, true); }
}

async function startBuildCurrent() {
  if (!currentBp) return toast('请先选择一个蓝图', true);
  try {
    const out = await api('/api/build/start', {
      method: 'POST',
      body: JSON.stringify({
        source: currentBp.source,
        id: currentBp.id,
        rotation: currentBp.rotation || 0,
        anchor: document.getElementById('bld-anchor')?.value || 'player',
        mode: document.getElementById('bld-mode')?.value || 'precise',
        consumeMaterials: Boolean(document.getElementById('bld-consume')?.checked),
        delayMs: Number(document.getElementById('bld-speed')?.value || 120),
        origin: { x: Number(document.getElementById('bld-x')?.value || 0), y: Number(document.getElementById('bld-y')?.value || 64), z: Number(document.getElementById('bld-z')?.value || 0) },
      }),
    });
    toast(out.message || '已开始建造！');
  } catch (e) { toast(e.message, true); }
}
async function buildCmd(cmd) {
  try { await api(`/api/build/${cmd}`, { method: 'POST', body: '{}' }); toast(`已发送 ${cmd}`); } catch (e) { toast(e.message, true); }
}
async function resumeBuildCheckpoint() {
  try { await api('/api/build/resume_checkpoint', { method: 'POST', body: '{}' }); toast('正在恢复上次建造'); } catch (e) { toast(e.message, true); }
}

// ==================== Bootstrap ====================

document.addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault();
    const modal = document.getElementById('cmd-palette-modal');
    if (modal?.classList.contains('hidden')) openCmdPalette();
    else closeCmdPalette();
  } else if (e.key === 'Escape') {
    closeCmdPalette();
    closeSkinWardrobe();
  }
});

(async function init() {
  const qParams = new URLSearchParams(location.search);
  const qTheme = qParams.get('theme');
  const curTheme = qTheme || document.documentElement.getAttribute('data-theme') || 'slate';
  setTheme(curTheme, false);
  bindStageClick();
  const wDrop = document.getElementById('wardrobe-drop-zone');
  const wModal = document.getElementById('skin-wardrobe-modal');
  if (wModal && wDrop) {
    wModal.addEventListener('dragover', (e) => { e.preventDefault(); wDrop.classList.add('dragover'); });
    wModal.addEventListener('dragleave', () => wDrop.classList.remove('dragover'));
    wModal.addEventListener('drop', (e) => {
      e.preventDefault();
      wDrop.classList.remove('dragover');
      const file = e.dataTransfer?.files?.[0];
      if (file && file.name.toLowerCase().endsWith('.png')) uploadCustomSkin(file);
    });
  }

  const qTab = qParams.get('tab');
  if (qTab && VALID_TABS.has(qTab)) switchTab(qTab);

  try { itemsZh = await api('/api/items_zh'); } catch {}
  try {
    const sl = await api('/api/skin/list');
    if (Array.isArray(sl.skins)) skinsCatalog = sl.skins;
  } catch {}
  initOrUpdateSkinViewer(currentSkinVariant);
  await refreshState();
  const qModal = qParams.get('modal');
  if (qModal === 'wardrobe') openSkinWardrobe();
  else if (qModal === 'palette') openCmdPalette();
  if (qParams.get('nosse') !== '1') connectSSE();
  setInterval(refreshState, 3000);
})();
