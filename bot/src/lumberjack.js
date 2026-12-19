// Pure-JS Autonomous Forest Lumberjack (v4.1) — zero extra MC items, zero native deps.
// Algorithms adapted from open-source Mineflayer/Baritone woodcutters:
// - Normal 1x1 trees (height <= 6): bottom-up reach harvest.
// - Tall / branching 1x1 trees (height > 6): pillar-up beside trunk + 26-neighbor top-down crown clear + full scaffold teardown.
// - Giant 2x2 trees (mega spruce/jungle, dark oak, pale oak): internal clockwise 2x2 spiral staircase ascent + top-down layer clear (no scaffolding needed!).
// - Batch FIFO round-robin: fell N trees first so earlier leaves decay naturally, then circle back oldest-first to vacuum fallen saplings & replant 1x1 / 2x2.

import pkgPathfinder from 'mineflayer-pathfinder';
import { Vec3 } from 'vec3';
import { equipBestTool } from './equip.js';

const { goals } = pkgPathfinder;

export const LOG_TYPES = [
  'oak_log',
  'birch_log',
  'spruce_log',
  'jungle_log',
  'acacia_log',
  'dark_oak_log',
  'cherry_log',
  'pale_oak_log',
  'mangrove_log',
];

export const SAPLING_FOR_LOG = {
  oak_log: 'oak_sapling',
  birch_log: 'birch_sapling',
  spruce_log: 'spruce_sapling',
  jungle_log: 'jungle_sapling',
  acacia_log: 'acacia_sapling',
  dark_oak_log: 'dark_oak_sapling',
  cherry_log: 'cherry_sapling',
  pale_oak_log: 'pale_oak_sapling',
  mangrove_log: 'mangrove_propagule',
};

export const WOOD_ALIASES = {
  any: LOG_TYPES,
  wood: LOG_TYPES,
  '木头': LOG_TYPES,
  '树': LOG_TYPES,
  oak: ['oak_log'],
  '橡木': ['oak_log'],
  '橡树': ['oak_log'],
  birch: ['birch_log'],
  '白桦': ['birch_log'],
  '桦木': ['birch_log'],
  spruce: ['spruce_log'],
  '云杉': ['spruce_log'],
  jungle: ['jungle_log'],
  '丛林': ['jungle_log'],
  acacia: ['acacia_log'],
  '金合欢': ['acacia_log'],
  dark_oak: ['dark_oak_log'],
  '深色橡木': ['dark_oak_log'],
  '黑橡木': ['dark_oak_log'],
  cherry: ['cherry_log'],
  '樱花': ['cherry_log'],
  '樱花木': ['cherry_log'],
  pale_oak: ['pale_oak_log'],
  '苍白橡木': ['pale_oak_log'],
  '苍白之园': ['pale_oak_log'],
  mangrove: ['mangrove_log'],
  '红树': ['mangrove_log'],
  '红树林': ['mangrove_log'],
};

export const VALID_TREE_SOIL = new Set([
  'dirt',
  'grass_block',
  'podzol',
  'coarse_dirt',
  'rooted_dirt',
  'mud',
  'moss_block',
  'mycelium',
  'pale_moss_block',
]);

export const HOUSE_BLOCK_HINTS = new Set([
  'cobblestone',
  'stone_bricks',
  'mossy_stone_bricks',
  'cracked_stone_bricks',
  'glass',
  'glass_pane',
  'torch',
  'wall_torch',
  'lantern',
  'soul_lantern',
  'chest',
  'trapped_chest',
  'barrel',
  'crafting_table',
  'furnace',
  'blast_furnace',
  'smoker',
  'bookshelf',
  'bricks',
  'mud_bricks',
  'white_wool',
]);

const TWO_BY_TWO_REQUIRED = new Set(['dark_oak_log', 'pale_oak_log']);
const SCAFFOLD_PREFS = ['dirt', 'cobblestone', 'netherrack', 'coarse_dirt', 'cobbled_deepslate', 'andesite', 'granite', 'diorite'];
const SPIRAL_OFFSETS = [
  [0, 0],
  [1, 0],
  [1, 1],
  [0, 1],
];

const NEIGHBORS_26 = [];
for (let dx = -1; dx <= 1; dx++) {
  for (let dy = -1; dy <= 1; dy++) {
    for (let dz = -1; dz <= 1; dz++) {
      if (dx === 0 && dy === 0 && dz === 0) continue;
      NEIGHBORS_26.push([dx, dy, dz]);
    }
  }
}

const NEIGHBORS_6 = [
  [1, 0, 0], [-1, 0, 0],
  [0, 1, 0], [0, -1, 0],
  [0, 0, 1], [0, 0, -1],
];

function stripNs(name) {
  const s = String(name || '').trim().toLowerCase();
  return s.startsWith('minecraft:') ? s.slice(10) : s;
}

function posKey(x, y, z) {
  return `${Math.floor(x)},${Math.floor(y)},${Math.floor(z)}`;
}

function toVec(p) {
  return new Vec3(Math.floor(p.x), Math.floor(p.y), Math.floor(p.z));
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export function resolveLogTargets(target = '') {
  const raw = String(target || '').trim().toLowerCase();
  if (!raw) return LOG_TYPES;
  if (raw in WOOD_ALIASES) return WOOD_ALIASES[raw];
  const bare = stripNs(raw);
  if (LOG_TYPES.includes(bare)) return [bare];
  if (LOG_TYPES.includes(`${bare}_log`)) return [`${bare}_log`];
  for (const [alias, list] of Object.entries(WOOD_ALIASES)) {
    if (alias !== 'any' && alias !== 'wood' && raw.includes(alias)) return list;
  }
  return LOG_TYPES;
}

export function isValidTreeSoil(blockName) {
  return VALID_TREE_SOIL.has(stripNs(blockName));
}

export function isLeafBlockName(blockName) {
  const n = stripNs(blockName);
  return n.endsWith('_leaves') || n === 'leaves';
}

export function isHouseHintBlock(blockName) {
  const n = stripNs(blockName);
  if (HOUSE_BLOCK_HINTS.has(n)) return true;
  if (
    n.endsWith('_planks') ||
    n.endsWith('_door') ||
    n.endsWith('_trapdoor') ||
    n.endsWith('_bed') ||
    n.endsWith('_stairs') ||
    n.endsWith('_slab') ||
    n.endsWith('_fence') ||
    n.endsWith('_fence_gate') ||
    n.endsWith('_glass_pane') ||
    n.endsWith('_carpet')
  ) {
    return true;
  }
  return false;
}

function isPersistentLeaf(block) {
  if (!block) return false;
  try {
    if (typeof block.getProperties === 'function') {
      const p = block.getProperties();
      if (p && (p.persistent === true || p.persistent === 'true')) return true;
    }
    if (block._properties && (block._properties.persistent === true || block._properties.persistent === 'true')) {
      return true;
    }
  } catch {}
  return false;
}

/**
 * Guard against chopping player wooden cabins/decorations.
 * Requires nearby natural (non-persistent) leaves and low adjacent house-block count.
 */
export function isNaturalTreeCluster(logs, getBlockAt) {
  if (!Array.isArray(logs) || logs.length === 0 || typeof getBlockAt !== 'function') {
    return false;
  }
  const logKeys = new Set(logs.map((b) => posKey(b.x ?? b.position?.x, b.y ?? b.position?.y, b.z ?? b.position?.z)));
  let minY = Infinity;
  let maxY = -Infinity;
  for (const b of logs) {
    const by = Math.floor(b.y ?? b.position?.y ?? 0);
    if (by < minY) minY = by;
    if (by > maxY) maxY = by;
  }
  const midY = minY + (maxY - minY) * 0.4;

  const leafSeen = new Set();
  const houseSeen = new Set();
  let naturalLeaves = 0;
  let upperLeaves = 0;
  let houseHints = 0;

  for (const b of logs) {
    const bx = Math.floor(b.x ?? b.position?.x ?? 0);
    const by = Math.floor(b.y ?? b.position?.y ?? 0);
    const bz = Math.floor(b.z ?? b.position?.z ?? 0);
    for (const [dx, dy, dz] of NEIGHBORS_6) {
      const nx = bx + dx;
      const ny = by + dy;
      const nz = bz + dz;
      const k = posKey(nx, ny, nz);
      if (logKeys.has(k)) continue;
      const nb = getBlockAt(new Vec3(nx, ny, nz));
      if (!nb) continue;
      const nName = stripNs(nb.name);
      if (nName === 'air' || nName === 'cave_air' || nName === 'void_air') continue;

      if (isLeafBlockName(nName) && !leafSeen.has(k)) {
        leafSeen.add(k);
        if (!isPersistentLeaf(nb)) {
          naturalLeaves += 1;
          if (ny >= midY) upperLeaves += 1;
        }
      } else if (isHouseHintBlock(nName) && !houseSeen.has(k)) {
        houseSeen.add(k);
        houseHints += 1;
      }
    }
  }

  // Player cabin protection: reject if touching >2 structural/furniture blocks.
  if (houseHints > 2) return false;
  // Require at least 2 natural leaves adjacent to logs (or >=3 in upper crown).
  if (naturalLeaves < 2 && upperLeaves < 3) return false;
  return true;
}

/**
 * Normalize log entries ({x,y,z,name}) and classify tree geometry:
 * - 'normal': 1x1 tree with height <= 6
 * - 'tall_1x1': 1x1 tree with height > 6 (e.g. tall spruce/birch/branching oak)
 * - 'tall_2x2': 2x2 footprint mega spruce/jungle/dark_oak/pale_oak
 */
export function classifyTree(logs) {
  if (!Array.isArray(logs) || logs.length === 0) {
    throw new Error('Tree cluster is empty');
  }
  const normalized = logs.map((b) => ({
    x: Math.floor(b.x ?? b.position?.x ?? 0),
    y: Math.floor(b.y ?? b.position?.y ?? 0),
    z: Math.floor(b.z ?? b.position?.z ?? 0),
    name: stripNs(b.name || 'oak_log'),
  }));

  let minY = Infinity;
  let maxY = -Infinity;
  const counts = new Map();
  const byPos = new Set();
  for (const b of normalized) {
    if (b.y < minY) minY = b.y;
    if (b.y > maxY) maxY = b.y;
    counts.set(b.name, (counts.get(b.name) || 0) + 1);
    byPos.add(posKey(b.x, b.y, b.z));
  }

  let logName = normalized[0].name;
  let bestCount = -1;
  for (const [k, c] of counts.entries()) {
    if (c > bestCount) {
      bestCount = c;
      logName = k;
    }
  }
  const saplingName = SAPLING_FOR_LOG[logName] || 'oak_sapling';
  const height = maxY - minY + 1;

  // Detect 2x2 base footprint across [minY, minY+1] (handles slight uneven forest terrain)
  const baseCandidates = normalized.filter((b) => b.y <= minY + 1);
  const colSet = new Set(baseCandidates.map((b) => `${b.x},${b.z}`));
  let squareOrigin = null;
  for (const b of baseCandidates) {
    const ox = b.x;
    const oz = b.z;
    if (
      colSet.has(`${ox},${oz}`) &&
      colSet.has(`${ox + 1},${oz}`) &&
      colSet.has(`${ox},${oz + 1}`) &&
      colSet.has(`${ox + 1},${oz + 1}`)
    ) {
      // Pick the lowest-Y corner if multiple match
      if (!squareOrigin || b.y < squareOrigin.y) {
        squareOrigin = { x: ox, y: minY, z: oz };
      }
    }
  }

  // Fallback check: verify upper trunk columns remain 2x2 if bottom had dirt slopes
  let is2x2 = Boolean(squareOrigin);
  if (is2x2 && height >= 4) {
    let doubleLayers = 0;
    for (let y = minY; y <= Math.min(maxY, minY + 3); y++) {
      const cnt = SPIRAL_OFFSETS.filter(([dx, dz]) =>
        byPos.has(posKey(squareOrigin.x + dx, y, squareOrigin.z + dz))
      ).length;
      if (cnt >= 3) doubleLayers += 1;
    }
    is2x2 = doubleLayers >= 2;
  }

  let baseOrigin;
  let baseSpots;
  if (is2x2 && squareOrigin) {
    baseOrigin = { x: squareOrigin.x, y: minY, z: squareOrigin.z };
    baseSpots = SPIRAL_OFFSETS.map(([dx, dz]) => {
      // Choose actual lowest log Y for each corner, defaulting to minY
      let sy = Infinity;
      for (const b of baseCandidates) {
        if (b.x === squareOrigin.x + dx && b.z === squareOrigin.z + dz) {
          sy = Math.min(sy, b.y);
        }
      }
      return { x: squareOrigin.x + dx, y: Number.isFinite(sy) ? sy : minY, z: squareOrigin.z + dz };
    });
  } else {
    const lowest = normalized
      .filter((b) => b.y === minY)
      .sort((a, b) => a.x - b.x || a.z - b.z)[0];
    baseOrigin = { x: lowest.x, y: lowest.y, z: lowest.z };
    baseSpots = [{ x: lowest.x, y: lowest.y, z: lowest.z }];
  }

  const kind = is2x2 ? 'tall_2x2' : height > 6 ? 'tall_1x1' : 'normal';
  return {
    kind,
    is2x2,
    requires2x2Saplings: is2x2 && TWO_BY_TWO_REQUIRED.has(logName),
    logName,
    saplingName,
    minY,
    maxY,
    height,
    baseOrigin,
    baseSpots,
    logs: normalized,
  };
}

/**
 * Generate internal clockwise 2x2 spiral-staircase ascent + top-down layer clear plan.
 * Zero scaffolding required: carves head-height steps right inside the 2x2 trunk!
 */
export function compute2x2SpiralPlan(cluster) {
  const { baseOrigin, minY, maxY, logs } = cluster;
  const ox = baseOrigin.x;
  const oz = baseOrigin.z;
  const logMap = new Map(logs.map((b) => [posKey(b.x, b.y, b.z), b]));

  const ascentSteps = [];
  const carvedKeys = new Set();
  const maxClimbY = Math.max(minY, maxY - 1);

  let stepIdx = 0;
  for (let y = minY; y <= maxClimbY; y++) {
    const [dx, dz] = SPIRAL_OFFSETS[stepIdx % 4];
    const sx = ox + dx;
    const sz = oz + dz;
    const carve = [];
    // Clear foot block (y) and head block (y+1) inside the trunk column so bot steps up smoothly
    for (const cy of [y, y + 1]) {
      const k = posKey(sx, cy, sz);
      if (logMap.has(k) && !carvedKeys.has(k)) {
        carve.push(logMap.get(k));
        carvedKeys.add(k);
      }
    }
    // Also ensure headroom above the previous step isn't blocked when ascending
    if (y > minY) {
      const [pdx, pdz] = SPIRAL_OFFSETS[(stepIdx - 1) % 4];
      const hk = posKey(ox + pdx, y + 1, oz + pdz);
      if (logMap.has(hk) && !carvedKeys.has(hk)) {
        carve.push(logMap.get(hk));
        carvedKeys.add(hk);
      }
    }
    ascentSteps.push({
      step: stepIdx,
      standPos: { x: sx, y, z: sz },
      carve,
    });
    stepIdx += 1;
  }

  // Remaining logs cleared strictly top-down (branches first within each Y layer, furthest from center first)
  const cx = ox + 0.5;
  const cz = oz + 0.5;
  const remaining = logs
    .filter((b) => !carvedKeys.has(posKey(b.x, b.y, b.z)))
    .sort((a, b) => {
      if (b.y !== a.y) return b.y - a.y;
      const da = Math.hypot(a.x - cx, a.z - cz);
      const db = Math.hypot(b.x - cx, b.z - cz);
      return db - da;
    });

  // Cover list: union of carved + remaining must contain every log
  return {
    ascentSteps,
    topDownLogs: remaining,
    allOrdered: [...ascentSteps.flatMap((s) => s.carve), ...remaining],
  };
}

/**
 * Generate scaffold pillar-up + top-down 26-neighbor crown/branch sweep + exact reverse teardown plan
 * for tall 1x1 trees (height > 6, e.g. large branching oak or tall spruce/birch).
 */
export function computeTall1x1Plan(cluster) {
  const { baseOrigin, minY, maxY, logs } = cluster;
  // Choose pillar column adjacent to base trunk (east +1 by default)
  const anchor = { x: baseOrigin.x + 1, y: minY, z: baseOrigin.z };
  const targetStandY = Math.max(minY, maxY - 2);
  const scaffoldCoords = [];
  for (let y = minY; y < targetStandY; y++) {
    scaffoldCoords.push({ x: anchor.x, y, z: anchor.z });
  }
  const teardownCoords = [...scaffoldCoords].reverse();

  // Order logs strictly top-down, clearing outer branches before central trunk at each Y layer
  const topDownLogs = [...logs].sort((a, b) => {
    if (b.y !== a.y) return b.y - a.y;
    const da = Math.hypot(a.x - baseOrigin.x, a.z - baseOrigin.z);
    const db = Math.hypot(b.x - baseOrigin.x, b.z - baseOrigin.z);
    return db - da;
  });

  return {
    pillarAnchor: anchor,
    targetStandY,
    scaffoldCoords,
    teardownCoords,
    topDownLogs,
  };
}

export class LumberjackController {
  constructor(getBot, store, isCancelledFn = () => false) {
    this.getBot = getBot;
    this.store = store;
    this.isCancelled = isCancelledFn;
  }

  _inventoryUsedSlots(bot) {
    return (bot.inventory?.items?.() || []).length;
  }

  _countItem(bot, name) {
    const bare = stripNs(name);
    let total = 0;
    for (const it of bot.inventory?.items?.() || []) {
      if (stripNs(it.name) === bare) total += Number(it.count || 0);
    }
    return total;
  }

  _findScaffoldItem(bot, preferredLog = '') {
    const items = bot.inventory?.items?.() || [];
    for (const pref of SCAFFOLD_PREFS) {
      const hit = items.find((it) => stripNs(it.name) === pref && it.count > 0);
      if (hit) return hit;
    }
    // Fallback to just-chopped logs only if no dirt/cobble available
    if (preferredLog) {
      const logHit = items.find((it) => stripNs(it.name) === stripNs(preferredLog) && it.count > 0);
      if (logHit) return logHit;
    }
    return items.find((it) => stripNs(it.name).endsWith('_log') && it.count > 0) || null;
  }

  _gatherConnectedLogs(bot, startBlock, allowedNames, maxLogs = 160) {
    const allowedSet = new Set(allowedNames);
    const startName = stripNs(startBlock.name);
    const queue = [toVec(startBlock.position)];
    const visited = new Set([posKey(queue[0].x, queue[0].y, queue[0].z)]);
    const logs = [];

    while (queue.length > 0 && logs.length < maxLogs) {
      const cur = queue.shift();
      const b = bot.blockAt(cur);
      if (!b) continue;
      const bName = stripNs(b.name);
      if (bName !== startName && !allowedSet.has(bName)) continue;
      logs.push({ x: cur.x, y: cur.y, z: cur.z, name: bName });

      for (const [dx, dy, dz] of NEIGHBORS_26) {
        const nx = cur.x + dx;
        const ny = cur.y + dy;
        const nz = cur.z + dz;
        const k = posKey(nx, ny, nz);
        if (visited.has(k)) continue;
        visited.add(k);
        const nb = bot.blockAt(new Vec3(nx, ny, nz));
        if (nb && stripNs(nb.name) === startName) {
          queue.push(new Vec3(nx, ny, nz));
        }
      }
    }
    return logs;
  }

  _findTreeBaseCandidates(bot, allowedNames, visitedBaseKeys, maxDist = 48) {
    const ids = allowedNames
      .map((n) => bot.registry?.blocksByName?.[n]?.id)
      .filter((id) => typeof id === 'number');
    if (!ids.length) return [];

    const positions = bot.findBlocks({
      matching: ids,
      maxDistance: maxDist,
      count: 64,
    }) || [];

    const seenTrees = new Set();
    const candidates = [];

    for (const rawPos of positions) {
      const p = toVec(rawPos);
      // Walk down to base of column if mid-trunk was found
      let base = p.clone();
      for (let i = 0; i < 24; i++) {
        const below = bot.blockAt(base.offset(0, -1, 0));
        if (below && allowedNames.includes(stripNs(below.name))) {
          base = base.offset(0, -1, 0);
        } else {
          break;
        }
      }
      const bk = posKey(base.x, base.y, base.z);
      if (visitedBaseKeys.has(bk) || seenTrees.has(bk)) continue;
      seenTrees.add(bk);

      // Soil check skips floating logs / wooden walls
      const ground = bot.blockAt(base.offset(0, -1, 0));
      if (!ground || !isValidTreeSoil(ground.name)) continue;

      const dist = bot.entity.position.distanceTo(base);
      candidates.push({ pos: base, dist });
    }

    candidates.sort((a, b) => a.dist - b.dist);
    return candidates;
  }

  async _safeGoto(bot, targetPos, range = 2.5) {
    if (this.isCancelled()) return false;
    try {
      await bot.pathfinder.goto(new goals.GoalNear(targetPos.x, targetPos.y, targetPos.z, range));
      return true;
    } catch {
      return false;
    }
  }

  async _digBlockAt(bot, posObj, useBestTool = true) {
    if (this.isCancelled()) return false;
    const p = toVec(posObj);
    const block = bot.blockAt(p);
    if (!block) return false;
    const bName = stripNs(block.name);
    if (bName === 'air' || bName === 'cave_air' || bName === 'void_air' || bName === 'water' || bName === 'lava') {
      return false;
    }

    const dist = bot.entity.position.distanceTo(p.offset(0.5, 0.5, 0.5));
    if (dist > 4.6) {
      await this._safeGoto(bot, p, 3.2);
    }
    if (this.isCancelled()) return false;

    const fresh = bot.blockAt(p);
    if (!fresh || stripNs(fresh.name) === 'air' || stripNs(fresh.name) === 'cave_air') return false;
    if (useBestTool) {
      try { await equipBestTool(bot, fresh); } catch {}
    }
    try {
      if (bot.entity.position.distanceTo(p.offset(0.5, 0.5, 0.5)) <= 5.2) {
        await bot.dig(fresh);
        return true;
      }
      if (bot.collectBlock?.collect) {
        await bot.collectBlock.collect(fresh);
        return true;
      }
    } catch {}
    return false;
  }

  async _seekForest(bot, allowedNames, visitedBaseKeys) {
    // 1. Check nearby first
    let found = this._findTreeBaseCandidates(bot, allowedNames, visitedBaseKeys, 32);
    if (found.length >= 2) return true;

    // 2. Check saved forest waypoint if fewer than 2 trees nearby
    for (const wpName of ['forest', '树林', '森林']) {
      const wp = this.store.getWaypoint?.(wpName);
      if (wp && wp.dimension === String(bot.game?.dimension || 'minecraft:overworld')) {
        await this._safeGoto(bot, new Vec3(wp.x, wp.y, wp.z), 4);
        found = this._findTreeBaseCandidates(bot, allowedNames, visitedBaseKeys, 48);
        if (found.length > 0) return true;
      }
    }

    // 3. Scan wider radius (48m)
    found = this._findTreeBaseCandidates(bot, allowedNames, visitedBaseKeys, 48);
    if (found.length > 0) {
      await this._safeGoto(bot, found[0].pos, 6);
      return true;
    }

    // 4. Explore up to 3 outward hops toward leaf clusters (avoiding water/lava)
    for (let hop = 0; hop < 3; hop++) {
      if (this.isCancelled()) return false;
      const leafBlock = bot.findBlock({
        matching: (b) => b && isLeafBlockName(b.name),
        maxDistance: 64,
      });
      if (leafBlock) {
        await this._safeGoto(bot, leafBlock.position, 6);
      } else {
        const angle = (hop * 2.1) + 0.5;
        const tx = Math.floor(bot.entity.position.x + Math.cos(angle) * 30);
        const ty = Math.floor(bot.entity.position.y);
        const tz = Math.floor(bot.entity.position.z + Math.sin(angle) * 30);
        await this._safeGoto(bot, new Vec3(tx, ty, tz), 6);
      }
      found = this._findTreeBaseCandidates(bot, allowedNames, visitedBaseKeys, 48);
      if (found.length > 0) return true;
    }
    return false;
  }

  async _pillarStepUp(bot, targetPos, preferredLog, placedScaffolds) {
    const p = toVec(targetPos);
    const existing = bot.blockAt(p);
    if (existing && stripNs(existing.name) !== 'air' && stripNs(existing.name) !== 'cave_air') {
      return false;
    }
    const item = this._findScaffoldItem(bot, preferredLog);
    if (!item) return false;
    try {
      await bot.equip(item, 'hand');
      const ref = bot.blockAt(p.offset(0, -1, 0));
      if (!ref || stripNs(ref.name) === 'air') return false;
      bot.setControlState?.('jump', true);
      await sleep(160);
      await bot.placeBlock(ref, new Vec3(0, 1, 0));
      placedScaffolds.push(p.clone());
      return true;
    } catch {
      return false;
    } finally {
      try { bot.setControlState?.('jump', false); } catch {}
    }
  }

  async _teardownScaffolds(bot, placedScaffolds) {
    // Tear down from highest to lowest so bot drops 1 block safely at a time (zero fall damage, zero leftover pillars!)
    const ordered = [...placedScaffolds].reverse();
    for (const sp of ordered) {
      if (this.isCancelled()) break;
      await this._digBlockAt(bot, sp, false);
    }
  }

  async _fellNormalTree(bot, cluster) {
    let felled = 0;
    const ordered = [...cluster.logs].sort((a, b) => a.y - b.y);
    for (const log of ordered) {
      if (this.isCancelled()) break;
      if (await this._digBlockAt(bot, log, true)) felled += 1;
    }
    return felled;
  }

  async _fellTall2x2Spiral(bot, cluster) {
    const plan = compute2x2SpiralPlan(cluster);
    let felled = 0;
    // Phase A: carve clockwise internal spiral staircase up inside the 2x2 trunk (no scaffolding needed!)
    for (const step of plan.ascentSteps) {
      if (this.isCancelled()) break;
      for (const blk of step.carve) {
        if (await this._digBlockAt(bot, blk, true)) felled += 1;
      }
      await this._safeGoto(bot, new Vec3(step.standPos.x, step.standPos.y, step.standPos.z), 1.4);
    }
    // Phase B: clear remaining crown, branches & trunk layers top-down safely back to ground
    for (const log of plan.topDownLogs) {
      if (this.isCancelled()) break;
      if (await this._digBlockAt(bot, log, true)) felled += 1;
    }
    return felled;
  }

  async _fellTall1x1Pillar(bot, cluster) {
    const plan = computeTall1x1Plan(cluster);
    const placedScaffolds = [];
    let felled = 0;
    try {
      // Clear any obstructive low leaf/log at anchor column, walk onto anchor, then pillar up
      await this._safeGoto(bot, new Vec3(plan.pillarAnchor.x, plan.pillarAnchor.y, plan.pillarAnchor.z), 1.5);
      for (const sp of plan.scaffoldCoords) {
        if (this.isCancelled()) break;
        // Clear leaves blocking headroom before jumping
        await this._digBlockAt(bot, { x: sp.x, y: sp.y + 1, z: sp.z }, false);
        await this._digBlockAt(bot, { x: sp.x, y: sp.y + 2, z: sp.z }, false);
        await this._pillarStepUp(bot, sp, cluster.logName, placedScaffolds);
      }
      // Sweep top-down logs & diagonal branches while elevated
      for (const log of plan.topDownLogs) {
        if (this.isCancelled()) break;
        if (await this._digBlockAt(bot, log, true)) felled += 1;
      }
    } finally {
      // Always clean up every placed scaffold block even on partial failure/cancel
      await this._teardownScaffolds(bot, placedScaffolds);
    }
    return felled;
  }

  async _pickupNearbyDrops(bot, centerPos, radius = 9, onlySaplingsOrLogs = false) {
    if (this.isCancelled()) return 0;
    const entities = Object.values(bot.entities || {});
    let picked = 0;
    for (const ent of entities) {
      if (this.isCancelled()) break;
      if (!ent || !ent.position) continue;
      const isItem = ent.name === 'item' || ent.type === 'object' && ent.objectType === 'Item';
      if (!isItem) continue;
      const dist = ent.position.distanceTo(centerPos);
      if (dist > radius) continue;
      if (onlySaplingsOrLogs) {
        const dropName = stripNs(ent.getDroppedItem?.()?.name || ent.metadata?.[8]?.itemName || '');
        if (dropName && !dropName.includes('sapling') && !dropName.includes('propagule') && !dropName.endsWith('_log') && dropName !== 'apple' && dropName !== 'stick') {
          continue;
        }
      }
      if (dist > 1.6) {
        await this._safeGoto(bot, ent.position, 1.2);
      }
      picked += 1;
    }
    return picked;
  }

  async _breakNearbyDecayingLeaves(bot, centerPos, maxBreaks = 4) {
    let broken = 0;
    for (let i = 0; i < maxBreaks; i++) {
      if (this.isCancelled()) break;
      const leaf = bot.findBlock({
        point: centerPos,
        matching: (b) => b && isLeafBlockName(b.name) && !isPersistentLeaf(b),
        maxDistance: 5,
      });
      if (!leaf) break;
      if (await this._digBlockAt(bot, leaf.position, false)) broken += 1;
    }
    return broken;
  }

  async _stepAsideFromSpot(bot, spotPos) {
    const p = toVec(spotPos);
    if (bot.entity.position.distanceTo(p) >= 1.4) return;
    const offsets = [[2, 0], [-2, 0], [0, 2], [0, -2]];
    for (const [dx, dz] of offsets) {
      const cand = p.offset(dx, 0, dz);
      const b = bot.blockAt(cand);
      const floor = bot.blockAt(cand.offset(0, -1, 0));
      if ((!b || stripNs(b.name) === 'air') && floor && stripNs(floor.name) !== 'air') {
        await this._safeGoto(bot, cand, 0.8);
        return;
      }
    }
  }

  async _replantStump(bot, stump) {
    const saplingItem = (bot.inventory?.items?.() || []).find((it) => stripNs(it.name) === stump.saplingName && it.count > 0);
    if (!saplingItem) {
      return { planted: 0, note: `缺少 ${stump.saplingName}` };
    }
    // Fallback check: keep saplings planted earlier and only consider empty valid spots
    const emptySpots = stump.baseSpots.filter((sp) => {
      const p = toVec(sp);
      const ground = bot.blockAt(p.offset(0, -1, 0));
      const slotBlock = bot.blockAt(p);
      return ground && isValidTreeSoil(ground.name) && (!slotBlock || stripNs(slotBlock.name) === 'air' || stripNs(slotBlock.name) === 'cave_air');
    });
    if (!emptySpots.length) {
      return { planted: 0, note: '' };
    }

    const have = this._countItem(bot, stump.saplingName);
    let spotsToPlant = emptySpots;

    if (stump.is2x2 && emptySpots.length > 1 && have < emptySpots.length) {
      if (stump.requires2x2Saplings) {
        return { planted: 0, note: `${stump.saplingName} 不足 ${emptySpots.length} 棵 (${have}/${emptySpots.length})` };
      }
      // Graceful 1-sapling fallback for giant spruce / jungle
      spotsToPlant = [emptySpots[0]];
    }

    let planted = 0;
    for (const sp of spotsToPlant) {
      if (this.isCancelled()) break;
      const p = toVec(sp);
      const ground = bot.blockAt(p.offset(0, -1, 0));
      const slotBlock = bot.blockAt(p);
      if (!ground || !isValidTreeSoil(ground.name)) continue;
      if (slotBlock && stripNs(slotBlock.name) !== 'air' && stripNs(slotBlock.name) !== 'cave_air') continue;

      const curSap = (bot.inventory?.items?.() || []).find((it) => stripNs(it.name) === stump.saplingName && it.count > 0);
      if (!curSap) break;

      await this._stepAsideFromSpot(bot, p);
      if (bot.entity.position.distanceTo(p) > 4.2) {
        await this._safeGoto(bot, p, 2.2);
      }
      try {
        await bot.equip(curSap, 'hand');
        await bot.placeBlock(ground, new Vec3(0, 1, 0));
        planted += 1;
      } catch {}
    }
    return { planted, note: planted > 0 ? '' : '未能种下树苗' };
  }

  async _harvestAndReplantBatch(bot, stumps, updateSteps, opts = {}) {
    const pickupRadius = Math.max(5, Math.min(18, Number(opts.pickupRadius ?? 13)));
    const leafWaitMs = Math.max(0, Math.min(6000, Number(opts.leafWaitMs ?? 2500)));
    const isSecondPass = Boolean(opts.isSecondPass);
    const maxLeafBreaks = isSecondPass ? 4 : 6;
    let totalPicked = 0;
    let totalPlanted = 0;
    const notes = [];

    for (let i = 0; i < stumps.length; i++) {
      if (this.isCancelled()) break;
      const stump = stumps[i];
      const center = toVec(stump.baseOrigin);
      await this._safeGoto(bot, center, 3.0);

      const elapsed = Date.now() - stump.felledAt;
      const needed = stump.is2x2 && stump.requires2x2Saplings ? 4 : 1;
      const isLowDropTree = stump.logName === 'jungle_log';

      // Tap reachable decaying leaves even if we already hold enough saplings (extra saplings + apples!)
      if (elapsed < 25000 || isLowDropTree || this._countItem(bot, stump.saplingName) < needed) {
        await this._breakNearbyDecayingLeaves(bot, center, maxLeafBreaks);
        if (!isSecondPass && this._countItem(bot, stump.saplingName) < needed && elapsed < 10000 && leafWaitMs > 0) {
          await sleep(Math.min(leafWaitMs, 10000 - elapsed));
        }
      }

      // Always vacuum all dropped saplings/apples/sticks/logs in wide 13m canopy radius
      totalPicked += await this._pickupNearbyDrops(bot, center, pickupRadius, false);

      updateSteps(3, `${isSecondPass ? '二次扫尾补种' : '自动补种树苗'} (${i + 1}/${stumps.length})…`);
      const rep = await this._replantStump(bot, stump);
      totalPlanted += rep.planted;
      if (rep.planted > 0) stump.replantedCount = (stump.replantedCount || 0) + rep.planted;
      if (rep.note && (!isSecondPass || rep.planted === 0)) notes.push(rep.note);
    }

    return { totalPicked, totalPlanted, notes };
  }

  /**
   * Main rolling-window forest lumberjack loop (v4.1.1):
   * 1) Seek forest if needed
   * 2) Fell trees (normal / tall 1x1 pillar / giant 2x2 spiral); every `revisitEvery` (default 3) trees,
   *    immediately revisit that mini-batch FIFO so drops never approach 5-minute despawn!
   * 3) Sweep each stump with a 13m canopy vacuum + low decaying leaf taps + replant (even if already holding 1 sapling).
   * 4) Finish with a second-pass cleanup sweep over all felled stumps to catch delayed leaf drops & fill shortages.
   */
  async runForestHarvest(options = {}) {
    const bot = this.getBot();
    if (!bot || !bot.entity) {
      return { ok: false, error: '实体伙伴尚未连入游戏', treesFelled: 0, logsChopped: 0, replanted: 0 };
    }
    const maxTrees = Math.max(1, Math.min(12, Math.floor(Number(options.trees || 4) || 4)));
    const revisitEvery = Math.max(1, Math.min(6, Math.floor(Number(options.revisitEvery ?? 3) || 3)));
    const pickupRadius = Math.max(5, Math.min(18, Number(options.pickupRadius ?? 13)));
    const allowedNames = resolveLogTargets(options.target || '');
    const seekForest = options.seekForest !== false;
    const returnToOrigin = Boolean(options.returnToOrigin);
    const originPos = toVec(bot.entity.position);
    const leafWaitMs = Math.max(0, Math.min(5000, Number(options.leafWaitMs ?? 2500)));
    const secondPassWaitMs = Math.max(0, Math.min(8000, Number(options.secondPassWaitMs ?? 4000)));

    const updateSteps = (activeIdx, detail) => {
      const labels = [
        '寻林定位自然树木',
        `滚动砍树（每 ${revisitEvery} 棵回访）`,
        `${pickupRadius} 格吸苗与轻拍树叶`,
        '补种与二次扫尾',
      ];
      const steps = labels.map((text, idx) => ({
        text,
        status: idx < activeIdx ? 'done' : idx === activeIdx ? 'active' : 'pending',
      }));
      this.store.setTask('lumber', detail, steps);
      this.store.planSteps = steps.map((s, i) => ({ id: i + 1, title: s.text, status: s.status }));
    };

    const visitedBaseKeys = new Set();
    const allFelled = [];
    let pendingBatch = [];
    let logsChopped = 0;
    let tallTrees = 0;
    let saplingBefore = 0;
    let totalReplanted = 0;
    let rollingSweeps = 0;
    let secondPassPickups = 0;
    const shortageNotes = [];

    // Phase 0: Seek Forest
    updateSteps(0, `正在寻找树林（目标 ${maxTrees} 棵）…`);
    if (seekForest) {
      await this._seekForest(bot, allowedNames, visitedBaseKeys);
    }

    // Track starting sapling count across allowed wood types
    for (const ln of allowedNames) {
      saplingBefore += this._countItem(bot, SAPLING_FOR_LOG[ln] || 'oak_sapling');
    }

    const flushPendingBatch = async () => {
      if (!pendingBatch.length || this.isCancelled()) return;
      rollingSweeps += 1;
      updateSteps(2, `第 ${rollingSweeps} 轮回访 ${pendingBatch.length} 处树桩 (${pickupRadius} 格吸苗)…`);
      const batchRes = await this._harvestAndReplantBatch(bot, pendingBatch, updateSteps, {
        pickupRadius,
        leafWaitMs,
        isSecondPass: false,
      });
      totalReplanted += batchRes.totalPlanted;
      shortageNotes.push(...batchRes.notes);
      pendingBatch = [];
    };

    // Phase 1–2: Rolling-window chop (revisits every `revisitEvery` trees so nothing despawns!)
    updateSteps(1, `滚动砍树中（0/${maxTrees}）…`);
    let tries = 0;
    while (allFelled.length < maxTrees && tries < maxTrees * 4) {
      if (this.isCancelled()) break;
      if (this._inventoryUsedSlots(bot) >= 33) {
        this.store.emitEvent?.('inv_full', '背包快满啦，先回去捡树苗种树！');
        break;
      }
      tries += 1;

      const cands = this._findTreeBaseCandidates(bot, allowedNames, visitedBaseKeys, 48);
      if (!cands.length) {
        if (!seekForest || !(await this._seekForest(bot, allowedNames, visitedBaseKeys))) {
          break;
        }
        continue;
      }

      const cand = cands[0];
      visitedBaseKeys.add(posKey(cand.pos.x, cand.pos.y, cand.pos.z));
      const baseBlock = bot.blockAt(cand.pos);
      if (!baseBlock || !allowedNames.includes(stripNs(baseBlock.name))) continue;

      const logs = this._gatherConnectedLogs(bot, baseBlock, allowedNames, 160);
      if (!logs.length) continue;

      // Mark all bottom log positions visited so a 2x2 tree isn't picked 4 times
      for (const l of logs) {
        if (l.y <= cand.pos.y + 1) visitedBaseKeys.add(posKey(l.x, l.y, l.z));
      }

      // Skip player wooden houses / artificial structures!
      if (!isNaturalTreeCluster(logs, (v) => bot.blockAt(v))) {
        continue;
      }

      const cluster = classifyTree(logs);
      if (cluster.kind !== 'normal') tallTrees += 1;
      updateSteps(1, `正在砍第 ${allFelled.length + 1}/${maxTrees} 棵（${cluster.kind === 'tall_2x2' ? '2×2 巨树螺旋' : cluster.kind === 'tall_1x1' ? '高树搭柱' : '普通树'} · ${cluster.height} 格高）`);

      let countHere = 0;
      if (cluster.kind === 'tall_2x2') {
        countHere = await this._fellTall2x2Spiral(bot, cluster);
      } else if (cluster.kind === 'tall_1x1') {
        countHere = await this._fellTall1x1Pillar(bot, cluster);
      } else {
        countHere = await this._fellNormalTree(bot, cluster);
      }

      if (countHere > 0) {
        logsChopped += countHere;
        const stump = {
          ...cluster,
          felledAt: Date.now(),
          replantedCount: 0,
        };
        allFelled.push(stump);
        pendingBatch.push(stump);
        // Quick grab of immediate ground drops before moving to next tree
        await this._pickupNearbyDrops(bot, toVec(cluster.baseOrigin), 5, false);

        // Rolling window: flush every `revisitEvery` trees before moving on!
        if (pendingBatch.length >= revisitEvery) {
          await flushPendingBatch();
        }
      }
    }

    // Flush any remaining unfanned stumps
    await flushPendingBatch();

    // Phase 4: Second-pass cleanup sweep across ALL felled stumps (catches late leaf-decay drops & fills shortages)
    if (allFelled.length > 0 && !this.isCancelled()) {
      const oldestElapsed = Date.now() - allFelled[0].felledAt;
      if (secondPassWaitMs > 0 && oldestElapsed < 12000) {
        await sleep(Math.min(secondPassWaitMs, 12000 - oldestElapsed));
      }
      updateSteps(3, `二次扫尾 ${allFelled.length} 处树桩（补捡迟落树苗/苹果）…`);
      const sweepRes = await this._harvestAndReplantBatch(bot, allFelled, updateSteps, {
        pickupRadius,
        leafWaitMs: 0,
        isSecondPass: true,
      });
      secondPassPickups = sweepRes.totalPicked;
      totalReplanted += sweepRes.totalPlanted;
      shortageNotes.push(...sweepRes.notes);
    }

    let saplingAfter = 0;
    for (const ln of allowedNames) {
      saplingAfter += this._countItem(bot, SAPLING_FOR_LOG[ln] || 'oak_sapling');
    }
    const saplingsGained = Math.max(0, saplingAfter + totalReplanted - saplingBefore);

    if (returnToOrigin && !this.isCancelled()) {
      await this._safeGoto(bot, originPos, 3);
    }

    // Only keep shortage warnings for stumps that still aren't replanted
    const remainingShortages = allFelled.some((s) => (s.replantedCount || 0) === 0)
      ? [...new Set(shortageNotes)].slice(0, 2)
      : [];
    const extra = remainingShortages.length ? `（提示：${remainingShortages.join('；')}）` : '';
    const msg = allFelled.length > 0
      ? `已砍伐 ${allFelled.length} 棵树（原木 ×${logsChopped}${tallTrees ? `，含高树/巨树 ${tallTrees} 棵` : ''}），滚动回访 ${rollingSweeps} 轮 + 二次扫尾，捡回树苗 ×${saplingsGained} 并补种 ${totalReplanted} 处${extra}`
      : '附近没找到可砍的自然树木（已自动跳过玩家木屋）';

    return {
      ok: allFelled.length > 0,
      message: msg,
      treesFelled: allFelled.length,
      tallTrees,
      logsChopped,
      saplingsGained,
      replanted: totalReplanted,
      rollingSweeps,
      secondPassPickups,
      revisitOrder: allFelled.map((s) => `${s.baseOrigin.x},${s.baseOrigin.y},${s.baseOrigin.z}`),
    };
  }
}
