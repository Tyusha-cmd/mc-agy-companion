/* Zero-CDN Three.js Textured Voxel 3D POV Renderer (v7.0)
 * Uses dynamic 26.2.jar block texture atlas (/api/mc-atlas.png + /api/mc-atlas.json)
 * with single-draw-call merged BufferGeometry, face culling, directional shading,
 * atmospheric fog, Orbit & First-Person camera modes, and Xiaoyi voxel avatar.
 */
(function () {
  'use strict';

  const FACES = [
    // +Y top (brightest)
    { dir: [0, 1, 0], shade: 1.0, slot: 'top', corners: [[0, 1, 1], [1, 1, 1], [1, 1, 0], [0, 1, 0]] },
    // -Y bottom (darkest)
    { dir: [0, -1, 0], shade: 0.56, slot: 'bottom', corners: [[0, 0, 0], [1, 0, 0], [1, 0, 1], [0, 0, 1]] },
    // +X east
    { dir: [1, 0, 0], shade: 0.78, slot: 'side', corners: [[1, 0, 1], [1, 0, 0], [1, 1, 0], [1, 1, 1]] },
    // -X west
    { dir: [-1, 0, 0], shade: 0.74, slot: 'side', corners: [[0, 0, 0], [0, 0, 1], [0, 1, 1], [0, 1, 0]] },
    // +Z south
    { dir: [0, 0, 1], shade: 0.88, slot: 'side', corners: [[0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]] },
    // -Z north
    { dir: [0, 0, -1], shade: 0.82, slot: 'side', corners: [[1, 0, 0], [0, 0, 0], [0, 1, 0], [1, 1, 0]] },
  ];

  // Fallback tile tint matching common names if exact block isn't in atlas manifest
  const BLOCK_ALIAS = {
    flowing_water: 'water',
    flowing_lava: 'lava',
    grass: 'grass_block',
    podzol: 'podzol',
    oak_wood: 'oak_log',
    spruce_wood: 'spruce_log',
    birch_wood: 'birch_log',
    dark_oak_wood: 'dark_oak_log',
    stripped_oak_log: 'oak_planks',
    stone_slab: 'stone',
    oak_slab: 'oak_planks',
    cobblestone_slab: 'cobblestone',
    oak_stairs: 'oak_planks',
    cobblestone_stairs: 'cobblestone',
    stone_brick_stairs: 'stone_bricks',
    oak_fence: 'oak_planks',
    torch: 'torch',
    wall_torch: 'torch',
    soul_torch: 'lantern',
    redstone_torch: 'torch',
    wheat: 'hay_block',
    carrots: 'farmland',
    potatoes: 'farmland',
    poppy: 'red_wool',
    dandelion: 'hay_block',
    sculk_sensor: 'sculk_catalyst',
    sculk_vein: 'sculk',
    trapped_chest: 'chest',
    ender_chest: 'obsidian',
    blast_furnace: 'furnace',
    smoker: 'furnace',
    deepslate_coal_ore: 'deepslate',
    deepslate_gold_ore: 'deepslate',
    deepslate_redstone_ore: 'deepslate',
    deepslate_lapis_ore: 'deepslate',
    deepslate_emerald_ore: 'deepslate',
    deepslate_copper_ore: 'deepslate',
    mangrove_log: 'dark_oak_log',
    mangrove_leaves: 'oak_leaves',
    azalea_leaves: 'oak_leaves',
    flowering_azalea_leaves: 'cherry_leaves',
    tall_seagrass: 'water',
    seagrass: 'water',
    kelp: 'water',
    lily_pad: 'moss_block',
    snow: 'snow_block',
  };

  function key3(x, y, z) {
    return `${x},${y},${z}`;
  }

  function makeLabelSprite(THREE, text, colorHex) {
    const canvas = document.createElement('canvas');
    const ctx = canvas.getContext('2d');
    const font = 'bold 26px "Segoe UI", "Microsoft YaHei", sans-serif';
    ctx.font = font;
    const tw = Math.ceil(ctx.measureText(text).width);
    canvas.width = Math.max(80, tw + 28);
    canvas.height = 44;
    ctx.fillStyle = 'rgba(11, 15, 24, 0.78)';
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(2, 2, canvas.width - 4, canvas.height - 4, 18);
    else ctx.rect(2, 2, canvas.width - 4, canvas.height - 4);
    ctx.fill();
    ctx.strokeStyle = colorHex;
    ctx.lineWidth = 3;
    ctx.stroke();
    ctx.font = font;
    ctx.fillStyle = '#f8fafc';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(text, canvas.width / 2, canvas.height / 2 + 1);

    const tex = new THREE.CanvasTexture(canvas);
    tex.minFilter = THREE.LinearFilter;
    if (THREE.sRGBEncoding) tex.encoding = THREE.sRGBEncoding;
    const mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthTest: false });
    const spr = new THREE.Sprite(mat);
    spr.scale.set((canvas.width / 44) * 0.56, 0.56, 1);
    spr.renderOrder = 20;
    return spr;
  }

  function isWaterBlockName(rawName) {
    const n = String(rawName || '').toLowerCase();
    return n === 'water' || n === 'flowing_water' || n === 'bubble_column';
  }

  class XiaoyiPov3D {
    constructor(canvas) {
      this.canvas = canvas;
      this.THREE = window.THREE;
      this.ready = false;
      this.active = false;
      this.mode = 'orbit'; // 'orbit' | 'fp'
      this.manifest = null;
      this.atlasTex = null;
      this.solidMesh = null;
      this.alphaMesh = null;
      this.waterMesh = null;
      this.entityGroup = null;
      this.avatarGroup = null;
      this.lastPov = null;

      // Orbit camera state
      this.orbitYaw = 0.72;
      this.orbitPitch = 0.54;
      this.orbitDist = 16.0;
      this.dragging = false;
      this.dragX = 0;
      this.dragY = 0;
      this._rafId = 0;
      this._disposed = false;

      if (!this.THREE || !canvas) return;
      try {
        this._initRenderer();
        this._bindPointer();
        this._loadAtlas();
        this.ready = true;
      } catch (err) {
        console.warn('[Pov3D] WebGL init failed:', err);
        this.ready = false;
      }
    }

    _initRenderer() {
      const THREE = this.THREE;
      this.renderer = new THREE.WebGLRenderer({ canvas: this.canvas, antialias: true, alpha: false, preserveDrawingBuffer: true });
      this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      if (THREE.sRGBEncoding) this.renderer.outputEncoding = THREE.sRGBEncoding;
      this.scene = new THREE.Scene();
      this.scene.background = new THREE.Color('#669bd1');
      this.scene.fog = new THREE.Fog('#669bd1', 18, 42);

      this.camera = new THREE.PerspectiveCamera(58, 16 / 9, 0.1, 100);
      this.entityGroup = new THREE.Group();
      this.scene.add(this.entityGroup);

      // Stylized Xiaoyi marker avatar at origin (0,0,0)
      this.avatarGroup = new THREE.Group();
      const bodyMat = new THREE.MeshBasicMaterial({ color: 0x6ec6b2 });
      const headMat = new THREE.MeshBasicMaterial({ color: 0xfff0e6 });
      const hairMat = new THREE.MeshBasicMaterial({ color: 0x8bc9c1 });
      const body = new THREE.Mesh(new THREE.BoxGeometry(0.55, 0.85, 0.3), bodyMat);
      body.position.y = 0.9;
      const head = new THREE.Mesh(new THREE.BoxGeometry(0.52, 0.52, 0.52), headMat);
      head.position.y = 1.62;
      const hair = new THREE.Mesh(new THREE.BoxGeometry(0.57, 0.24, 0.57), hairMat);
      hair.position.y = 1.80;
      const legL = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.48, 0.26), new THREE.MeshBasicMaterial({ color: 0x324258 }));
      legL.position.set(-0.14, 0.24, 0);
      const legR = legL.clone();
      legR.position.x = 0.14;
      this.avatarGroup.add(body, head, hair, legL, legR);
      this.scene.add(this.avatarGroup);

      // Subtle floor compass ring under origin
      const ringGeo = new THREE.RingGeometry(0.62, 0.72, 32);
      const ringMat = new THREE.MeshBasicMaterial({ color: 0x6ec6b2, side: THREE.DoubleSide, transparent: true, opacity: 0.65 });
      const ring = new THREE.Mesh(ringGeo, ringMat);
      ring.rotation.x = -Math.PI / 2;
      ring.position.y = 0.04;
      this.avatarGroup.add(ring);

      this.resize();
      window.addEventListener('resize', () => this.resize());
    }

    _loadAtlas() {
      const THREE = this.THREE;
      fetch('/api/mc-atlas.json')
        .then((r) => r.json())
        .then((manifest) => {
          this.manifest = manifest;
          const loader = new THREE.TextureLoader();
          loader.load('/api/mc-atlas.png', (tex) => {
            tex.magFilter = THREE.NearestFilter;
            tex.minFilter = THREE.NearestFilter;
            tex.generateMipmaps = false;
            tex.flipY = true;
            if (THREE.sRGBEncoding) tex.encoding = THREE.sRGBEncoding;
            this.atlasTex = tex;
            this.solidMat = new THREE.MeshBasicMaterial({ map: tex, vertexColors: true });
            this.alphaMat = new THREE.MeshBasicMaterial({
              map: tex,
              vertexColors: true,
              alphaTest: 0.45,
              side: THREE.DoubleSide,
              depthWrite: true,
            });
            this.waterMat = new THREE.MeshBasicMaterial({
              map: tex,
              color: 0x6ab4ff,
              vertexColors: true,
              transparent: true,
              opacity: 0.78,
              side: THREE.FrontSide,
              depthWrite: false,
            });
            if (this.lastPov) this.updateSnapshot(this.lastPov);
          });
        })
        .catch(() => {});
    }

    _bindPointer() {
      const c = this.canvas;
      c.addEventListener('pointerdown', (e) => {
        if (this.mode !== 'orbit') return;
        this.dragging = true;
        this.dragX = e.clientX;
        this.dragY = e.clientY;
        try { c.setPointerCapture(e.pointerId); } catch {}
      });
      c.addEventListener('pointermove', (e) => {
        if (!this.dragging || this.mode !== 'orbit') return;
        const dx = e.clientX - this.dragX;
        const dy = e.clientY - this.dragY;
        this.dragX = e.clientX;
        this.dragY = e.clientY;
        this.orbitYaw -= dx * 0.008;
        this.orbitPitch = Math.max(0.18, Math.min(1.42, this.orbitPitch + dy * 0.007));
      });
      const endDrag = () => { this.dragging = false; };
      c.addEventListener('pointerup', endDrag);
      c.addEventListener('pointercancel', endDrag);
      c.addEventListener('wheel', (e) => {
        if (this.mode !== 'orbit') return;
        e.preventDefault();
        this.orbitDist = Math.max(5.5, Math.min(28, this.orbitDist + (e.deltaY > 0 ? 1.2 : -1.2)));
      }, { passive: false });
    }

    resize() {
      if (!this.renderer || !this.canvas) return;
      const rect = this.canvas.parentElement?.getBoundingClientRect();
      const w = Math.max(320, Math.floor((rect?.width || this.canvas.clientWidth || 960)));
      const h = Math.max(240, Math.floor((rect?.height || this.canvas.clientHeight || 520)));
      if (this.canvas.width !== w || this.canvas.height !== h) {
        this.renderer.setSize(w, h, false);
        this.camera.aspect = w / h;
        this.camera.updateProjectionMatrix();
      }
    }

    setMode(mode) {
      this.mode = mode === 'fp' ? 'fp' : 'orbit';
      if (this.avatarGroup) this.avatarGroup.visible = this.mode === 'orbit';
      this._renderOnce();
    }

    resetCamera() {
      this.orbitYaw = 0.72;
      this.orbitPitch = 0.54;
      this.orbitDist = 16.0;
      this._renderOnce();
    }

    setActive(flag) {
      this.active = Boolean(flag);
      if (this.active && !this._rafId && !this._disposed) {
        this.resize();
        const tick = () => {
          if (!this.active || this._disposed) {
            this._rafId = 0;
            return;
          }
          this._renderOnce();
          this._rafId = requestAnimationFrame(tick);
        };
        this._rafId = requestAnimationFrame(tick);
      } else if (!this.active && this._rafId) {
        cancelAnimationFrame(this._rafId);
        this._rafId = 0;
      }
    }

    _resolveBlockInfo(rawName) {
      const n = String(rawName || '').toLowerCase();
      const blocks = this.manifest?.blocks || {};
      if (blocks[n]) return blocks[n];
      if (BLOCK_ALIAS[n] && blocks[BLOCK_ALIAS[n]]) return blocks[BLOCK_ALIAS[n]];
      if (n.includes('leaves')) return blocks.oak_leaves;
      if (n.includes('planks')) return blocks.oak_planks;
      if (n.includes('log')) return blocks.oak_log;
      if (n.includes('deepslate')) return blocks.deepslate;
      if (n.includes('ore')) return blocks.iron_ore;
      if (n.includes('water')) return blocks.water;
      if (n.includes('sand')) return blocks.sand;
      if (n.includes('stone') || n.includes('brick')) return blocks.stone;
      if (n.includes('wool') || n.includes('bed')) return blocks.white_wool;
      return { top: this.manifest?.defaultTile || 0, side: this.manifest?.defaultTile || 0, bottom: this.manifest?.defaultTile || 0, alpha: false };
    }

    _tileUV(tileIdx) {
      const grid = Number(this.manifest?.grid || 16);
      const col = tileIdx % grid;
      const row = Math.floor(tileIdx / grid);
      const pad = 0.002; // slight UV inset prevents texture bleeding across tiles
      const step = 1 / grid;
      const u0 = col * step + pad;
      const u1 = (col + 1) * step - pad;
      // flipY = true: row 0 is at v=1..1-step
      const v1 = 1 - row * step - pad;
      const v0 = 1 - (row + 1) * step + pad;
      return [u0, v0, u1, v1];
    }

    _buildGeometry(blocks, solidMap, waterMap, passKind) {
      const THREE = this.THREE;
      const positions = [];
      const uvs = [];
      const colors = [];
      const indices = [];
      let vCount = 0;

      for (let i = 0; i < blocks.length; i++) {
        const [bx, by, bz, rawName] = blocks[i];
        const info = this._resolveBlockInfo(rawName);
        if (!info) continue;
        const isWater = isWaterBlockName(rawName);
        const kind = isWater ? 'water' : (info.alpha ? 'alpha' : 'solid');
        if (kind !== passKind) continue;
        const topWaterDrop = isWater && !waterMap.has(key3(bx, by + 1, bz)) && !solidMap.has(key3(bx, by + 1, bz)) ? 0.12 : 0;

        for (let f = 0; f < FACES.length; f++) {
          const face = FACES[f];
          const nx = bx + face.dir[0];
          const ny = by + face.dir[1];
          const nz = bz + face.dir[2];
          const nKey = key3(nx, ny, nz);
          if (solidMap.has(nKey)) continue;
          if (isWater && waterMap.has(nKey)) continue;

          const tileIdx = info[face.slot] ?? info.side ?? 0;
          const [u0, v0, u1, v1] = this._tileUV(tileIdx);
          const sh = face.shade;
          const uvOrder = [[u0, v0], [u1, v0], [u1, v1], [u0, v1]];

          for (let c = 0; c < 4; c++) {
            const corner = face.corners[c];
            const cy = corner[1] === 1 && topWaterDrop > 0 ? 1 - topWaterDrop : corner[1];
            positions.push(bx - 0.5 + corner[0], by - 0.5 + cy, bz - 0.5 + corner[2]);
            uvs.push(uvOrder[c][0], uvOrder[c][1]);
            colors.push(sh, sh, sh);
          }
          indices.push(vCount, vCount + 1, vCount + 2, vCount, vCount + 2, vCount + 3);
          vCount += 4;
        }
      }

      if (vCount === 0) return null;
      const geom = new THREE.BufferGeometry();
      geom.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
      geom.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
      geom.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
      geom.setIndex(indices);
      geom.computeBoundingSphere();
      return geom;
    }

    updateSnapshot(pov) {
      if (!this.ready || !pov) return;
      this.lastPov = pov;
      if (!this.solidMat || !this.manifest) return; // Wait until atlas loads
      const THREE = this.THREE;

      // Dimension & time-of-day atmospheric sky + fog
      const dim = String(pov.dimension || 'overworld');
      let skyHex = '#6fa6db';
      if (dim.includes('nether')) skyHex = '#4a1b18';
      else if (dim.includes('end')) skyHex = '#141122';
      else if (pov.inDeepDark) skyHex = '#061820';
      else {
        const tod = Number(pov.timeOfDay ?? 6000);
        if (tod >= 12541 && tod <= 23458) skyHex = '#10192b';
        else if (tod >= 11500 && tod < 12541) skyHex = '#c58068';
        else skyHex = '#669bd1';
      }
      this.scene.background.set(skyHex);
      this.scene.fog.color.set(skyHex);

      // Update block meshes
      const blocks = Array.isArray(pov.blocks) ? pov.blocks : [];
      const solidSet = new Set();
      const waterSet = new Set();
      for (let i = 0; i < blocks.length; i++) {
        const [bx, by, bz, rawName] = blocks[i];
        if (isWaterBlockName(rawName)) {
          waterSet.add(key3(bx, by, bz));
          continue;
        }
        const info = this._resolveBlockInfo(rawName);
        if (info && !info.alpha) solidSet.add(key3(bx, by, bz));
      }

      if (this.solidMesh) {
        this.scene.remove(this.solidMesh);
        this.solidMesh.geometry.dispose();
        this.solidMesh = null;
      }
      if (this.alphaMesh) {
        this.scene.remove(this.alphaMesh);
        this.alphaMesh.geometry.dispose();
        this.alphaMesh = null;
      }
      if (this.waterMesh) {
        this.scene.remove(this.waterMesh);
        this.waterMesh.geometry.dispose();
        this.waterMesh = null;
      }

      const solidGeom = this._buildGeometry(blocks, solidSet, waterSet, 'solid');
      if (solidGeom) {
        this.solidMesh = new THREE.Mesh(solidGeom, this.solidMat);
        this.solidMesh.renderOrder = 1;
        this.scene.add(this.solidMesh);
      }
      const alphaGeom = this._buildGeometry(blocks, solidSet, waterSet, 'alpha');
      if (alphaGeom) {
        this.alphaMesh = new THREE.Mesh(alphaGeom, this.alphaMat);
        this.alphaMesh.renderOrder = 2;
        this.scene.add(this.alphaMesh);
      }
      const waterGeom = this._buildGeometry(blocks, solidSet, waterSet, 'water');
      if (waterGeom) {
        this.waterMesh = new THREE.Mesh(waterGeom, this.waterMat);
        this.waterMesh.renderOrder = 3;
        this.scene.add(this.waterMesh);
      }

      // Face avatar along bot yaw
      if (this.avatarGroup) {
        this.avatarGroup.rotation.y = Number(pov.yaw || 0);
        this.avatarGroup.visible = this.mode === 'orbit';
      }

      // Rebuild entities as crisp miniature Minecraft-style voxel figurines
      while (this.entityGroup.children.length > 0) {
        const ch = this.entityGroup.children.pop();
        if (ch.traverse) {
          ch.traverse((o) => {
            if (o.geometry) o.geometry.dispose();
            if (o.material) {
              if (o.material.map) o.material.map.dispose();
              o.material.dispose();
            }
          });
        }
      }
      const entities = Array.isArray(pov.entities) ? pov.entities : [];
      for (const e of entities) {
        const color = e.kind === 'owner' ? '#38bdf8' : e.kind === 'hostile' ? '#f87171' : e.kind === 'warden' ? '#c084fc' : e.kind === 'villager' ? '#34d399' : '#fbbf24';
        const g = new THREE.Group();
        g.position.set(Number(e.dx || 0), Number(e.dy || 0), Number(e.dz || 0));
        const fig = new THREE.Group();
        fig.rotation.y = Number(e.yaw || 0);
        const skinCol = e.kind === 'owner' ? 0xf5d7c4 : e.kind === 'villager' ? 0xd9a77e : e.kind === 'hostile' ? 0xe5e7eb : e.kind === 'warden' ? 0x164e63 : 0xfde68a;
        let labelY = 1.95;
        if (e.kind === 'item') {
          const itemBox = new THREE.Mesh(new THREE.BoxGeometry(0.32, 0.32, 0.32), new THREE.MeshBasicMaterial({ color }));
          itemBox.position.y = 0.28;
          fig.add(itemBox);
          labelY = 0.85;
        } else if (e.kind === 'passive') {
          const body = new THREE.Mesh(new THREE.BoxGeometry(0.58, 0.42, 0.78), new THREE.MeshBasicMaterial({ color }));
          body.position.y = 0.48;
          const head = new THREE.Mesh(new THREE.BoxGeometry(0.38, 0.36, 0.36), new THREE.MeshBasicMaterial({ color: 0xfef3c7 }));
          head.position.set(0, 0.62, 0.44);
          fig.add(body, head);
          labelY = 1.22;
        } else {
          const scale = e.kind === 'warden' ? 1.35 : 1.0;
          const legs = new THREE.Mesh(new THREE.BoxGeometry(0.42 * scale, 0.56 * scale, 0.24 * scale), new THREE.MeshBasicMaterial({ color: 0x334155 }));
          legs.position.y = 0.28 * scale;
          const torso = new THREE.Mesh(new THREE.BoxGeometry(0.48 * scale, 0.62 * scale, 0.28 * scale), new THREE.MeshBasicMaterial({ color }));
          torso.position.y = 0.86 * scale;
          const head = new THREE.Mesh(new THREE.BoxGeometry(0.46 * scale, 0.46 * scale, 0.46 * scale), new THREE.MeshBasicMaterial({ color: skinCol }));
          head.position.y = 1.40 * scale;
          fig.add(legs, torso, head);
          labelY = 1.88 * scale;
        }
        g.add(fig);
        const spr = makeLabelSprite(THREE, String(e.name || e.kind).slice(0, 10), color);
        spr.position.y = labelY;
        g.add(spr);
        this.entityGroup.add(g);
      }

      this._renderOnce();
    }

    _renderOnce() {
      if (!this.renderer) return;
      if (this.mode === 'fp' && this.lastPov) {
        const yaw = Number(this.lastPov.yaw || 0);
        const pitch = Number(this.lastPov.pitch || 0);
        this.camera.position.set(0, 1.62, 0);
        const lookDist = 10;
        const lx = -Math.sin(yaw) * Math.cos(pitch) * lookDist;
        const ly = 1.62 + Math.sin(pitch) * lookDist;
        const lz = -Math.cos(yaw) * Math.cos(pitch) * lookDist;
        this.camera.lookAt(lx, ly, lz);
      } else {
        const cx = Math.sin(this.orbitYaw) * Math.cos(this.orbitPitch) * this.orbitDist;
        const cy = Math.sin(this.orbitPitch) * this.orbitDist + 1.2;
        const cz = Math.cos(this.orbitYaw) * Math.cos(this.orbitPitch) * this.orbitDist;
        this.camera.position.set(cx, cy, cz);
        this.camera.lookAt(0, 0.4, 0);
      }
      this.renderer.render(this.scene, this.camera);
    }

    dispose() {
      this._disposed = true;
      this.setActive(false);
      if (this.renderer) this.renderer.dispose();
    }
  }

  window.XiaoyiPov3D = XiaoyiPov3D;
})();
