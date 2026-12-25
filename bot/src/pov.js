// Zero-dependency native MC 26.2 3D Voxel POV Snapshot builder (v6.0).
// Performs 6-neighbor surface culling and caps output for smooth 60fps panel rendering.

import { Vec3 } from 'vec3';
import { stripNs } from './state.js';

const SKIP_BLOCKS = new Set(['air', 'cave_air', 'void_air', 'structure_void', 'light']);
const TRANSPARENT_BLOCKS = new Set([
  'air', 'cave_air', 'void_air', 'water', 'flowing_water', 'glass', 'ice',
  'torch', 'wall_torch', 'soul_torch', 'lantern', 'short_grass', 'tall_grass',
  'fern', 'large_fern', 'poppy', 'dandelion', 'oak_leaves', 'spruce_leaves',
  'birch_leaves', 'jungle_leaves', 'acacia_leaves', 'dark_oak_leaves', 'cherry_leaves',
  'pale_oak_leaves', 'mangrove_leaves', 'vine', 'snow', 'ladder',
]);

function isSolidOccluder(bot, x, y, z) {
  const b = bot.blockAt?.(new Vec3(x, y, z));
  if (!b) return false;
  const n = stripNs(b.name);
  if (SKIP_BLOCKS.has(n) || TRANSPARENT_BLOCKS.has(n)) return false;
  return b.boundingBox === 'block';
}

export function buildPovSnapshot(bot, store, opts = {}) {
  if (!bot?.entity?.position) {
    return { ok: false, error: '实体坐标尚未就绪' };
  }
  const rXZ = Math.max(4, Math.min(9, Number(opts.radiusXZ || 7)));
  const rY = Math.max(3, Math.min(6, Number(opts.radiusY || 4)));
  const maxBlocks = Math.max(120, Math.min(900, Number(opts.maxBlocks || 680)));

  const pos = bot.entity.position;
  const bx = Math.floor(pos.x);
  const by = Math.floor(pos.y);
  const bz = Math.floor(pos.z);

  const blocks = [];
  // Prioritize closer rings first so capping always preserves foreground
  for (let dist = 0; dist <= rXZ && blocks.length < maxBlocks; dist++) {
    for (let dx = -dist; dx <= dist && blocks.length < maxBlocks; dx++) {
      for (let dz = -dist; dz <= dist && blocks.length < maxBlocks; dz++) {
        if (Math.max(Math.abs(dx), Math.abs(dz)) !== dist) continue;
        for (let dy = -2; dy <= rY && blocks.length < maxBlocks; dy++) {
          const x = bx + dx;
          const y = by + dy;
          const z = bz + dz;
          const blk = bot.blockAt?.(new Vec3(x, y, z));
          if (!blk) continue;
          const name = stripNs(blk.name);
          if (!name || SKIP_BLOCKS.has(name)) continue;

          // 6-face surface culling: skip completely hidden underground solids
          if (
            !TRANSPARENT_BLOCKS.has(name) &&
            isSolidOccluder(bot, x + 1, y, z) &&
            isSolidOccluder(bot, x - 1, y, z) &&
            isSolidOccluder(bot, x, y + 1, z) &&
            isSolidOccluder(bot, x, y - 1, z) &&
            isSolidOccluder(bot, x, y, z + 1) &&
            isSolidOccluder(bot, x, y, z - 1)
          ) {
            continue;
          }
          blocks.push([x - pos.x, y - pos.y, z - pos.z, name]);
        }
      }
    }
  }

  const ownerName = String(store?.config?.owner || '').toLowerCase();
  const entities = [];
  for (const ent of Object.values(bot.entities || {})) {
    if (!ent || !ent.position || ent === bot.entity) continue;
    const dx = ent.position.x - pos.x;
    const dy = ent.position.y - pos.y;
    const dz = ent.position.z - pos.z;
    const d = Math.hypot(dx, dy, dz);
    if (d > rXZ + 8 || d < 0.2) continue;
    const ename = stripNs(ent.name || ent.displayName || '');
    let kind = 'other';
    if (ent.type === 'player') {
      kind = ownerName && String(ent.username || '').toLowerCase() === ownerName ? 'owner' : 'player';
    } else if (ename === 'warden') {
      kind = 'warden';
    } else if (ent.type === 'hostile') {
      kind = 'hostile';
    } else if (ename === 'villager') {
      kind = 'villager';
    } else if (ent.type === 'animal' || ent.type === 'passive') {
      kind = 'animal';
    } else if (ename === 'item' || ent.type === 'object') {
      kind = 'item';
    } else {
      continue;
    }
    entities.push({
      kind,
      name: ent.username || ename || kind,
      dx: Number(dx.toFixed(2)),
      dy: Number(dy.toFixed(2)),
      dz: Number(dz.toFixed(2)),
      dist: Number(d.toFixed(1)),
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
    entities: entities.slice(0, 32),
    ts: Date.now(),
  };
}
