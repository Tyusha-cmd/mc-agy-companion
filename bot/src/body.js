// Body language & CPM 3D gesture animation bridge (uses verified MC 26.2 `/cpm animate` syntax).

import { isSafeUser } from './state.js';

export const EMOTE_LIST = Object.freeze([
  'happy',
  'wave',
  'shy',
  'starry',
  'angry',
  'sad',
  'sleepy',
  'hug',
  'pet',
  'think',
]);

export class BodyController {
  constructor(getBot, store) {
    this.getBot = getBot;
    this.store = store;
    this.lastEmoteAt = 0;
    this.lastSneakGreetAt = 0;
    this.busy = false;
  }

  _sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  async _lookSeq(frames, stepMs = 240) {
    const bot = this.getBot();
    if (!bot || !bot.entity) return;
    const baseYaw = bot.entity.yaw;
    for (const [dyaw, pitch] of frames) {
      try {
        await bot.look(baseYaw + dyaw, pitch, true);
      } catch {
        return;
      }
      await this._sleep(stepMs);
    }
  }

  sendCpmEmote(emoteId, value = 1) {
    const bot = this.getBot();
    if (!bot || !this.store.config.cpmEmotesEnabled) return false;
    if (!EMOTE_LIST.includes(emoteId)) return false;
    if (!isSafeUser(bot.username)) return false;
    const now = Date.now();
    if (now - this.lastEmoteAt < 800) return false;
    this.lastEmoteAt = now;
    const val = value ? 1 : 0;
    try {
      this.store.enqueueCommand(bot, `/cpm animate ${bot.username} ${emoteId} ${val}`).catch(() => {});
      return true;
    } catch {
      return false;
    }
  }

  async triggerEmote(emoteId = 'happy') {
    const bot = this.getBot();
    const id = EMOTE_LIST.includes(emoteId) ? emoteId : 'happy';
    this.sendCpmEmote(id, 1);
    if (!bot || !bot.entity || this.busy || bot.isSleeping) return true;
    this.busy = true;
    let jumpOn = false;
    let sneakOn = false;
    try {
      if (id === 'happy' || id === 'starry') {
        jumpOn = true;
        bot.setControlState('jump', true);
        await this._sleep(180);
        bot.setControlState('jump', false);
        jumpOn = false;
        await this._lookSeq([[0, -0.22], [0.08, 0.08], [-0.08, 0.08], [0, 0]], 190);
      } else if (id === 'wave') {
        try { bot.swingArm('right'); } catch {}
        await this._sleep(160);
        try { bot.swingArm('right'); } catch {}
        await this._lookSeq([[0.12, -0.05], [-0.12, -0.05], [0, 0]], 200);
      } else if (id === 'shy') {
        await this._lookSeq([[0.16, 0.25], [-0.14, 0.3], [0, 0.12]], 260);
      } else if (id === 'angry') {
        await this._lookSeq([[0.28, 0.05], [-0.28, 0.05], [0.22, 0.05], [0, 0]], 180);
      } else if (id === 'sad' || id === 'sleepy') {
        await this._lookSeq([[0, 0.48], [0, 0.38]], 360);
      } else if (id === 'think') {
        await this._lookSeq([[0.18, -0.22], [0.22, -0.18], [0, 0]], 280);
      } else if (id === 'pet' || id === 'hug') {
        sneakOn = true;
        bot.setControlState('sneak', true);
        await this._sleep(260);
        bot.setControlState('sneak', false);
        sneakOn = false;
        await this._lookSeq([[0.1, -0.1], [-0.1, -0.1], [0, 0]], 220);
      }
    } finally {
      if (jumpOn) {
        try { bot.setControlState('jump', false); } catch {}
      }
      if (sneakOn) {
        try { bot.setControlState('sneak', false); } catch {}
      }
      this.busy = false;
    }
    return true;
  }

  async sneakGreet() {
    const bot = this.getBot();
    if (!bot || !bot.entity || bot.isSleeping) return;
    const now = Date.now();
    if (now - this.lastSneakGreetAt < 4500) return;
    this.lastSneakGreetAt = now;
    try {
      bot.setControlState('sneak', true);
      await this._sleep(200);
      bot.setControlState('sneak', false);
      await this._sleep(160);
      bot.setControlState('sneak', true);
      await this._sleep(200);
      bot.setControlState('sneak', false);
    } catch {
      // ignore
    } finally {
      try { bot.setControlState('sneak', false); } catch {}
    }
    this.sendCpmEmote('happy', 1);
  }

  tickIdleLook() {
    const bot = this.getBot();
    if (!bot || !bot.entity || this.busy || this.store.activeTask) return;
    if (bot.isSleeping || bot.pvp?.target) return;
    const ownerInfo = this.store.findOwnerEntity(bot);
    if (!ownerInfo) return;
    const dist = bot.entity.position.distanceTo(ownerInfo.entity.position);
    if (dist <= 10) {
      const targetPos = ownerInfo.entity.position.offset(0, 1.6, 0);
      bot.lookAt(targetPos, false).catch(() => {});
      // Respond to crouching hello!
      if (ownerInfo.entity.metadata?.[0] & 0x02) {
        this.sneakGreet().catch(() => {});
      }
    }
  }
}
