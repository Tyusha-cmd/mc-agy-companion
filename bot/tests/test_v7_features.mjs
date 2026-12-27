import assert from 'node:assert/strict';
import { buildPovSnapshot } from '../src/pov.js';
import { VALID_COMPANION_MODES } from '../src/state.js';

// 1. VALID_COMPANION_MODES includes 'free'
assert.equal(VALID_COMPANION_MODES.has('free'), true, 'free mode must be supported');

// 2. Expanded POV snapshot culls fully occluded blocks and keeps surface/transparent blocks
const blocksMap = new Map();
for (let x = -3; x <= 3; x++) {
  for (let z = -3; z <= 3; z++) {
    blocksMap.set(`${x},-1,${z}`, 'grass_block');
    blocksMap.set(`${x},-2,${z}`, 'stone');
    blocksMap.set(`${x},-3,${z}`, 'stone');
  }
}
// Interior stone at (0,-2,0) surrounded by grass/stone on all 6 sides -> must be culled
const mockBot = {
  entity: { position: { x: 0.5, y: 0, z: 0.5 }, yaw: 0.2, pitch: -0.1 },
  game: { dimension: 'minecraft:overworld' },
  time: { timeOfDay: 6000 },
  health: 19,
  food: 18,
  blockAt: (v) => {
    const k = `${Math.floor(v.x)},${Math.floor(v.y)},${Math.floor(v.z)}`;
    return blocksMap.has(k) ? { name: blocksMap.get(k) } : { name: 'air' };
  },
  entities: {
    1: { type: 'mob', name: 'cow', position: { x: 3.5, y: 0, z: 2.5 }, yaw: 1.1 },
    2: { type: 'player', username: 'Steve', position: { x: -2.0, y: 0, z: -1.5 }, yaw: -0.4 },
  },
};
const snap = buildPovSnapshot(mockBot, { config: { owner: 'Steve' }, inDeepDark: false });
assert.equal(snap.ok, true);
const hasHiddenInterior = snap.blocks.some((b) => b[0] === 0 && b[1] === -2 && b[2] === 0);
assert.equal(hasHiddenInterior, false, 'fully occluded interior block must be culled');
const hasOwner = snap.entities.some((e) => e.kind === 'owner' && e.name === 'Steve' && typeof e.yaw === 'number');
assert.equal(hasOwner, true, 'owner entity with yaw must be included');
assert.equal(Array.isArray(snap.surfaceMap) && snap.surfaceMap.length >= 49, true, 'top-down surfaceMap must capture surface cells');
assert.equal(snap.surfaceMap.some((c) => c[0] === 0 && c[1] === 0 && c[3] === 'grass_block'), true, 'center surfaceMap cell must be grass_block');

console.log('ALL v7.1 bot checks passed (3/3)');
