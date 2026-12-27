// Native MC 26.2 3D Voxel POV Snapshot builder (v7.0).
// Performs 6-neighbor surface culling, prioritizes nearby exposed terrain,
// and streams compact block + entity metadata for the Three.js textured renderer.

import { Vec3 } from 'vec3';
import { stripNs } from './state.js';

const SKIP_BLOCKS = new Set(['air', 'cave_air', 'void_air', 'structure_void', 'light']);
const TRANSPARENT_BLOCKS = new Set([
  'air', 'cave_air', 'void_air', 'water', 'flowing_water', 'glass', 'ice',
  'torch', 'wall_torch', 'soul_torch', 'lantern', 'short_grass', 'tall_grass',
  'fern', 'large_fern', 'poppy', 'dandelion', 'oak_leaves', 'spruce_leaves',
  'birch_leaves', 'jungle_leaves', 'acacia_leaves', 'dark_oak_leaves', 'cherry_leaves',
  'pale_oak_leaves', 'mangrove_leaves', 'vine', 'snow', 'ladder', 'sugar_cane',
  'wheat', 'carrots', 'potatoes', 'beetroots',
]);

function isSolidOccluder(bot, x, y, z) {
  const b = bot.blockAt?.(new Vec3(x, y, z));
  if (!b) return false;
  const n = stripNs(b.name);
  if (!n || SKIP_BLOCKS.has(n) || TRANSPARENT_BLOCKS.has(n)) return false;
  return true;
}

export function buildPovSnapshot(bot, store, opts = {}) {
  if (!bot || !bot.entity) {
    return { ok: false, error: '伙伴尚未上线' };
  }
  const radius = Math.max(4, Math.min(12, Number(opts.radius ?? 10)));
  const minDy = Number(opts.minDy ?? -4);
  const maxDy = Number(opts.maxDy ?? 7);
  const maxBlocks = Math.max(120, Math.min(1100, Number(opts.maxBlocks ?? 900)));

  const pos = bot.entity.position;
  const bx = Math.floor(pos.x);
  const by = Math.floor(pos.y);
  const bz = Math.floor(pos.z);
  const candidates = [];

  for (let dy = minDy; dy <= maxDy; dy++) {
    for (let dx = -radius; dx <= radius; dx++) {
      for (let dz = -radius; dz <= radius; dz++) {
        const d2 = dx * dx + dz * dz;
        if (d2 > radius * radius + 2) continue;
        const wx = bx + dx;
        const wy = by + dy;
        const wz = bz + dz;
        const b = bot.blockAt?.(new Vec3(wx, wy, wz));
        if (!b) continue;
        const name = stripNs(b.name);
        if (!name || SKIP_BLOCKS.has(name)) continue;

        // Keep transparent blocks + any solid block with at least 1 exposed neighbor
        const isTransparent = TRANSPARENT_BLOCKS.has(name);
        if (!isTransparent) {
          const fullyHidden =
            isSolidOccluder(bot, wx + 1, wy, wz) &&
            isSolidOccluder(bot, wx - 1, wy, wz) &&
            isSolidOccluder(bot, wx, wy + 1, wz) &&
            isSolidOccluder(bot, wx, wy - 1, wz) &&
            isSolidOccluder(bot, wx, wy, wz + 1) &&
            isSolidOccluder(bot, wx, wy, wz - 1);
          if (fullyHidden) continue;
        }
        // Skip grass tufts / flowers cluttering cube grid
        if (name === 'short_grass' || name === 'tall_grass' || name === 'fern' || name === 'large_fern') continue;
        candidates.push({ dx, dy, dz, name, d2: d2 + Math.abs(dy) * 0.8 });
      }
    }
  }

  candidates.sort((a, b) => a.d2 - b.d2);
  const blocks = candidates.slice(0, maxBlocks).map((c) => [c.dx, c.dy, c.dz, c.name]);

  // Xaero-style top-down surface terrain map (37x37 default)
  const mapRadius = Math.max(8, Math.min(20, Number(opts.mapRadius ?? 18)));
  const MAP_IGNORE = new Set([
    'air', 'cave_air', 'void_air', 'structure_void', 'light',
    'short_grass', 'tall_grass', 'fern', 'large_fern',
    'torch', 'wall_torch', 'soul_torch', 'snow',
  ]);
  const surfaceMap = [];
  for (let dx = -mapRadius; dx <= mapRadius; dx++) {
    for (let dz = -mapRadius; dz <= mapRadius; dz++) {
      const wx = bx + dx;
      const wz = bz + dz;
      for (let wy = by + 16; wy >= by - 14; wy--) {
        const sb = bot.blockAt?.(new Vec3(wx, wy, wz));
        if (!sb) continue;
        const sname = stripNs(sb.name);
        if (!sname || MAP_IGNORE.has(sname)) continue;
        surfaceMap.push([dx, dz, wy - by, sname]);
        break;
      }
    }
  }

  // Nearby entities relative to bot position
  const ownerLower = String(store?.config?.owner || '').trim().toLowerCase();
  const entities = [];
  for (const ent of Object.values(bot.entities || {})) {
    if (!ent || !ent.position || ent === bot.entity) continue;
    const dx = ent.position.x - pos.x;
    const dy = ent.position.y - pos.y;
    const dz = ent.position.z - pos.z;
    const d = Math.hypot(dx, dy, dz);
    if (d > 26) continue;
    const ename = stripNs(ent.name || ent.type || '');
    const uName = String(ent.username || '').toLowerCase();
    let kind = 'passive';
    if (ent.type === 'player' && ownerLower && uName === ownerLower) {
      kind = 'owner';
    } else if (ent.type === 'player') {
      kind = 'player';
    } else if (ename === 'warden') {
      kind = 'warden';
    } else if (ename === 'villager' || ename === 'wandering_trader') {
      kind = 'villager';
    } else if (ent.type === 'hostile' || /zombie|skeleton|creeper|spider|enderman|witch|pillager|vindicator|evoker|ravager|blaze|ghast|piglin_brute|drowned|husk|stray|phantom|breeze|creaking/.test(ename)) {
      kind = 'hostile';
    } else if (ename === 'item' || ent.type === 'orb') {
      kind = 'item';
    } else if (ent.type === 'other' || ent.type === 'object' || ent.type === 'projectile') {
      continue;
    }
    entities.push({
      kind,
      name: ent.username || ename || kind,
      dx: Number(dx.toFixed(2)),
      dy: Number(dy.toFixed(2)),
      dz: Number(dz.toFixed(2)),
      dist: Number(d.toFixed(1)),
      yaw: Number((ent.yaw || 0).toFixed(2)),
    });
  }
  entities.sort((a, b) => a.dist - b.dist);

  return {
    ok: true,
    pos: { x: Number(pos.x.toFixed(1)), y: Number(pos.y.toFixed(1)), z: Number(pos.z.toFixed(1)) },
    yaw: Number((bot.entity.yaw || 0).toFixed(3)),
    pitch: Number((bot.entity.pitch || 0).toFixed(3)),
    dimension: String(bot.game?.dimension || 'minecraft:overworld'),
    timeOfDay: Number(bot.time?.timeOfDay ?? 6000),
    health: Math.round(Number(bot.health ?? 20)),
    food: Math.round(Number(bot.food ?? 20)),
    inDeepDark: Boolean(store?.inDeepDark),
    blocks,
    surfaceMap,
    mapRadius,
    entities: entities.slice(0, 36),
    ts: Date.now(),
  };
}
