# MC AGY Companion v7.0

> 基于 **Antigravity CLI (`agy`)** + **三套精绘二次元 64×64 Slim 皮肤与衣橱系统** + **Airi × Modrinth 极简控制台（含 `Ctrl+K` 命令面板与 Three.js 真贴图 3D 视野）** + **对话/行动双通道 0 秒打断 + SSE 流式回复 + 分句流水线 Edge-TTS** + **自主陪伴生活与冒险日记** 的 Minecraft 26.2 全能陪玩搭子。

![Control Panel Preview](assets/panel_preview.png)

![Blueprint Builder Preview](assets/builder_preview.png)

![HUD Preview](assets/hud_preview.png)

## 怎么打开独立控制面板

- **启动自动弹出**：双击桌面 **`启动MC陪玩`** 后自动以无边框独立窗口打开（Edge / Chrome `--app=` 模式）。
- **随时唤起**：游戏内或桌面随时按 **`Alt+P`**，面板内按 **`Ctrl+K`** 唤起全局模糊搜索命令面板。
- **托盘菜单**：右键系统托盘图标 → 点击加粗默认项 **`打开独立控制面板 (Alt+P)`**。

## v7.0 核心升级（二次元皮肤重绘 + Airi×Modrinth 减负 UI + 真贴图 3D POV + 双通道流式大脑）

- **精绘二次元 64×64 Slim 皮肤与衣橱系统 (`scripts/build_3d_skins.py`, `src/skin_manager.py`)**：
  - 彻底重绘三套柔和色偏渐变二次元皮肤：**`青柠学院 (mint_3d)`** / **`樱猫卫衣 (sakura_3d)`** / **`星穹魔女 (starry_3d)`**（对应三套 CPM 3D 模型），告别僵硬色块感；
  - 新增 **晓伊的衣橱**：支持本地 64×64 / 64×32 PNG 皮肤上传（Pillow 校验 + 512KB 上限）、MC 正版用户名一键拉取皮肤（Ashcon + Mojang sessionserver 双回退）、自定义皮肤安全删除。
- **Airi × Modrinth 极简桌面控制台 (`panel/`)**：
  - 顶部精简为 52px 导航栏与 5 大标签（`陪伴主页` / `晓伊视角` / `背包与探索` / `蓝图建造` / `设置`），`开发者与联机高级设置` 默认折叠收纳；
  - **黄金 36% / 64% 陪伴主页**：左侧大尺寸 WebGL `skinview3d` 舞台（全身取景 + 点击挥手气泡互动 + 4 颗核心状态按钮 + 实时音量波形），右侧宽敞 SSE 流式聊天窗 + 单一 MC 26.2 原版 9 格快捷栏；
  - 全套自定义主题滑块/下拉菜单/开关（零原生浏览器蓝条），新增 **`Ctrl+K` 全局命令面板**（快速切皮肤、触发技能、跳页与换肤色主题）。
- **Three.js 真贴图 3D 视野 (`晓伊视角` + `panel/pov3d.js`, `src/mc_icons.py`)**：
  - 离线内置 MIT 许可 `three@0.149.0`（0 CDN），通过本机正版 `26.2.jar` 按需动态拼接 **256×256（16×16）方块贴图图集**（含草地/树叶灰度生物群系着色与樱花树叶保色，零 Mojang 资产入库，缺失 JAR 时自动平滑回退程序化像素纹理）；
  - 单次合并 `BufferGeometry` + 六面剔除 + sRGB 色彩还原 + 独立半透明水面层（邻水剔除 + 真实 0.12 格岸线落差）+ 体素化实体小人偶与朝向标签；支持 **自由环绕 3D** 与 **第一人称 3D** 视角切换；`bot/src/pov.js` 扫描范围升级至 `radius=10, dy=-4..+7, maxBlocks=900`。
- **Voxta × Mindcraft 双通道大脑、流式语音、自主生活与冒险日记**：
  - **对话与行动线程解耦**：`src/main.py` 分离 `_action_worker_loop` 与取消令牌 `_action_gen`，做任务期间也能随时聊天秒回，`/action {"action":"stop"}` 实现 0 秒级打断；
  - **SSE 实时推送 + 流式回复 + 分句流水线 TTS**：新增 `/api/events` SSE 通道、`AgyBrain.extract_partial_reply()` 实时推送 `chat_delta`、`Edge-TTS` 按句预取流水线播报并实时输出麦克风/语音波形电平；
  - **自主陪伴生活 (`free` 模式 + `autonomous_life`)**：空闲时自动拾取掉落物、收割并补种成熟农作物、主人低血量时主动奔赴救主，支持 `/config` 热切换；
  - **冒险日记记忆 (`journal`)**：自动记录重要经历并注入 `[ADVENTURE_JOURNAL]` 对话上下文，在 `背包与探索` 页直观回看；
  - **Win32 玻璃悬浮胶囊 HUD 升级 (`src/hud.py`)**：集成 5 柱实时音浪波形与晓伊状态迷你行。
- **v7.0 全套验证成绩**：Python 回归测试 **50 / 50 PASS**（v4 + v5 + v6 + v7）、Node.js 校验 **6 套全绿**（15 个 Bot JS + 面板 JS）、官方 Mojang **MC 26.2 实机 E2E 5 / 5 PASS**（742 真实方块 POV + `cow_yaw`、真实 `26.2.jar` 256×256 图集、三套内置皮肤、`free` 模式与 `autonomousLife` 热切换、14ms 停机打断、分类理箱 20 件并保留钻石剑）、**8 张无头 Chrome 真 WebGL 截图逐张审计修复**（修复皮肤全身取景、Three.js `sRGBEncoding` 色彩还原、邻水剔除与体素小人偶、背包页 1360×920 排版）。

## v6.0 已有核心能力（闭环自救 + 原版像素图标 + 生存管家）

- **Modrinth×Bento 控制台全面重做 (`panel/`)**：告别拥挤荧光框与底部裁切，采用深炭灰层级色差设计（三套主题：**`曜黑工作台 slate`** / **`樱雾奶白 sakura`** / **`星夜曜紫 nebula`**，兼容 `?theme=mint`）。主屏聚焦 3D 人物舞台 + 宽敞对话流 + 任务/快捷栏，其余收纳进右侧三合一抽屉（`背包与箱子` / `2D 雷达` / `路标与记忆`）。
- **WebGL 真 3D 角色舞台 (`panel/vendor/skinview3d.bundle.js`)**：离线打包 `skinview3d@3.4.2`（0 CDN，MIT 许可），支持待机/散步/招手/疾跑/挖矿动作与 360° 拖拽；若浏览器不支持 WebGL 自动平滑回退 CSS3D。
- **本机 MC 26.2 原版像素图标服务 (`src/mc_icons.py`)**：自动只读定位本机正版 `26.2.jar`（零版权素材上传仓库！），按需 LRU 缓存提取 **796 物品 + 1,269 方块** 真实像素图标，全面点亮快捷栏、装备槽、36 格背包与蓝图缺料清单。
- **实时 3D 方块视角 (`晓伊视角` Tab + `bot/src/pov.js`)**：零依赖原生体素投影（6 面遮挡剔除），支持 **3D 等轴全景** / **第一人称透视** 切换，实时显示主人/怪物/监守者/村民/动物/掉落物与位置标签，切离标签页自动休眠零耗能。
- **Mindcraft 风格 Helium 闭环自纠错大脑 (`src/agent_loop.py`)**：
  - 简单口令仍走 0ms 零额度快车道，1 步成功的动作零额外浪费；
  - 复杂目标失败（如缺工具/缺材料/路不通）或主动标记 `goal_continue=true` 时，自动把 `[ACTION_FEEDBACK]` 与最新 `[BOT_DELTA]` 回传给 Helium 进行自主纠错（上限 1～5 步可调），面板顶部实时展示闭环轨迹芯片（如 `#0 mine ✗ → #1 recursive_craft ✓ → #2 mine ✓`）。
- **语音触发防误触 (`src/audio_stt.py`)**：支持 **持续收音** / **唤醒词触发**（默认 `晓伊,小伊,小艺,xiaoyi`，唤醒后 15 秒免重复追问）/ **按键说话 PTT**（右 Alt / F8 / CapsLock / 鼠标侧键 1），开黑/看视频零误触。
- **全套生存管家与战斗进阶技能 (`bot/src/`)**：
  - **智能分类理箱 (`storage.js`)**：按装备/红石/农产/战利品/木材/矿石/方块自动归类存入附近箱子/木桶，保护随身工具且 `try/finally` 关闭容器；
  - **动物喂养繁殖 (`farming.js`)**：小麦/胡萝卜/种子/熟肉自动喂养牛羊猪鸡马狼等，内置 5 分钟冷却去重；
  - **自动附魔与酿造 (`alchemy.js`)**：附魔台自动放青金石与装备，酿造台按配方自动投料并给出缺料诊断；
  - **死亡自动安全跑尸 (`recover_items` + `auto_corpse_run`)**：记录 `lastDeathPos`（跳过深暗之域），重生后安全跑回捡包并重新穿甲，带 90s 防死循环冷却；
  - **鞘翅自动滑翔跟飞 (`elytra.js`)**：有鞘翅且露天距离 ≥20 格自动起飞放烟花，否则无感回退寻路；
  - **Bloodhound 伤害来源追踪 (`combat.js`)** 与 **毒食禁吃清单 (`BANNED_FOODS`)**：遭袭时优先锁敌反打（+35 评分加成，8s 窗口），严格禁吃腐肉/河豚/蜘蛛眼/毒马铃薯/紫颂果/迷之炖菜/生鸡肉。
- **全套验证成绩**：Python 单元测试 **42 / 42 PASS**（含真实本机 `26.2.jar` PNG 图标提取与路径穿越防护）、Node.js 校验 **6 套全绿**（含 15 个 Bot JS 模块语法校验）、官方 Mojang **MC 26.2 真实服务端实测 E2E 6 / 6 PASS**（含实时 POV 226 方块+实体、真实喂牛、真实分类理箱 22 件并保留钻石剑、真实死亡跑尸回收、16 格自由落体水桶 MLG 满血存活）。

## v5.0 已有核心能力（自动上下文压缩 / 场景预设 / 物理战斗 / B 站 WBI）

- **自动上下文压缩续接 (`src/agy_brain.py`)**：告别第 40 轮硬重置失忆！默认第 36 轮自动触发滚动摘要压缩（离线/失败自动降级本地结构化摘要），新会话首轮自动挂载 `[CONVERSATION_HANDOFF_SUMMARY]` 无缝续接；控制台「大脑」页支持进度条查看与 **「立即压缩上下文」**。
- **持久轻量副脑 (`ask_eco`)**：修复旧版 `eco` 模式每轮冷启动丢缓存的坑！主动巡检改由独立持久 `Hydrogen-Low` 子进程承载，复用系统提示词 Prompt Cache 并携带主会话摘要。
- **一键场景预设 (`SCENE_PRESETS` / `POST /api/preset`)**：把 8 组分散参数收口成 4 个场景卡片——**`日常开黑`** / **`极致省额`** / **`生电建造`** / **`矿洞探险`**，支持面板一键切换与 0ms 语音指令（如 `切换省额模式`）。
- **真实 MC 物理战斗修复 (`bot/src/combat.js`)**：
  - **两阶段真下落帧跳劈暴击**：起跳帧不挥刀，精准等到 `!onGround && velocity.y < -0.04` 下落帧触发 1.5× 暴击；
  - **1050ms 满蓄力弹道弓 + 连续追瞄**：拉弓期间每 tick 按 `solveBallisticAim` 重算目标提前量直到满蓄力释放；
  - **斧头破盾** + **末影人 2 格头顶安全棚**（自动搭方块卡身位）。
- **极限水桶 MLG 防摔与岩浆俯仰修复 (`bot/src/reflex.js`, `bot/src/index.js`)**：修复岩浆倒水俯仰角 Bug（`Math.PI/2` → `-Math.PI/2` 朝脚下）；新增 **20Hz 坠落监测水桶 MLG 救命**（下界自动禁用），落地后自动收水。
- **B 站 WBI 动态签名 + 可选 Cookie + 封面多模态参考 (`src/bilibili_blueprint.py`)**：纯标准库实现 `w_rid/wts` 签名、透传 `-352/-403/412` 风控诊断提示、支持脱敏保存可选 Cookie、修复通道 B 调用函数名 Bug 并自动附带视频封面供 AI 草图参考外观配色。
- **长途跟随不断线 + 村民交易助手 + 2D 实时战术雷达 (`bot/src/skills.js`, `bot/src/state.js`, `panel/`)**：监听 `respawn` 维度切换自动跟进下界传送门、主人划船自动上下船；支持 `查村民交易` / `找经验修补`（中文附魔别名 + `try/finally` 关闭交易窗）；总览页内置 Zero-CDN Canvas **2D 实时战术雷达**（适配三套主题，显示主人/怪物/监守者/村民/箱子/坐标与朝向锥）。

## v4.2 已有亮点（零额外 MC 物品 / 0 显存 / 纯 JS）

- **全怪物 PvE 战神战斗引擎 (`bot/src/combat.js`，0 AGY 额度消耗)**：借鉴 `minecraftHawkEye`（抛物线重力/阻力迭代弹道预判）与 `mineflayer-custom-pvp`（1.9+ 蓄力冷却、跳劈 1.5× 暴击、W-Tap 疾跑击退、举盾走位），内置 **40 种怪物分怪专精策略**：
  - 监守者 `warden` 绝对避战交由深暗之域潜行撤离；嘎吱怪 `creaking` 自动找并拆毁 `creaking_heart` 核心；旋风人 `breeze` 免疫箭矢强制纯近战；恶魂火球 / 潜影贝追踪弹自动反打弹反；苦力怕风筝+举盾；末影人防对视修脚；女巫/洞穴蜘蛛/凋灵骷髅/远古守卫者自动喝牛奶解异常；血量 ≤9 自动切副手不死图腾 + 金苹果 + 抗火药水；≥3 只群怪防包围拉扯。
  - 支持 0ms 语音/聊天指令：`清怪`、`切弓`、`近战`、`战神模式`、`撤退`。
- **B 站建筑教程双通道解析器 (`src/bilibili_blueprint.py`)**：
  - **通道 A（0 额度 100% 精准）**：抓简介 + UP 主置顶评论 + 热评，直链 `.litematic`/`.schem` 自动安全下载导入（含 HTTPS + SSRF 私网拦截 + 15MB 上限），网盘链接自动提取并高亮**提取码**；
  - **通道 B（无投影兜底）**：使用独立隔离 AGY 会话读取标题/简介/分P/置顶评论/CC 字幕摘要，编译生成参考草图并明示提示（生电仍优先用 `.litematic`）。
- **零损智商 AGY 额度省流策略 (`quota_saver_mode`: `balanced` / `eco` / `max`)**：
  - 增量状态 Prompt（`[BOT_DELTA]` 仅传变动字段，保护 KV 缓存命中）；
  - 静止画面指数退避 + 960px/q72 看屏压缩；
  - `eco` 模式下主动巡检分流独立 `Hydrogen-Low`（绝不污染 `Helium` 主对话缓存）；
  - 战斗击杀/反弹火球/图腾保命/深暗避险/伐木完工全部 0ms 本地播报，并在控制台实时显示 `quota_stats`。
- **自动寻林伐木 + 滚动吸苗补种 (`bot/src/lumberjack.js`)**：普通树直砍、1×1 高树搭柱清枝拆柱、2×2 巨树内部螺旋阶梯、防拆木屋保护；每砍 3 棵滚动回访 + **13 格**大半径吸苗 + 轻拍低处腐烂树叶 + 整批结束二次扫尾。
- **深暗之域五层潜行避险 (`bot/src/reflex.js`)**：7 种幽匿/强化深板岩同时屏蔽寻路与挖掘，5 级实时侦测（监守者 `<28m` / 尖啸体与感测体 `<12m` / 黑暗效果 / `deep_dark` 群系 / 幽匿 `<8m`），触发后自动蹲下潜行、停止挖矿与自动插火把并静步撤离。

## v4.0 核心升级（吸收 Mindcraft / GeminiCat / minecraft-companion / Voyager / Project AIRI / Baritone / Litematica 精华）

### 1. Atelier 独立桌面控制台 UI 大改版（100% Zero-CDN 离线可用）
- **三套即时切换主题**：**星雾薄荷（`mint`）**、**樱花晨曦（`sakura` 浅色毛玻璃）**、**星穹夜紫（`nebula`）**，记忆保存于 `localStorage`。
- **活态 3D Slim 舞台**：全息发光圆台、氛围光晕随状态联动、5 组姿态动画（`呼吸待机 / 散步 / 招手 / 欢呼 / 挖矿`）与 360° 拖拽预览、影棚四视图与 CPM 3D 皮肤一键切换。
- **45+ 定制内联 SVG 图标 + 全量动画拨动开关**（彻底替换原生粗糙复选框）。
- **一站式陪玩工作台**：
  - **多步任务计划时间轴** + 一键宏流程（`筹备铁工具` / `整理共享箱` / `回基地休整`）；
  - **基地传送点（Waypoints）** 与 **长期记忆便签（Memory Notes）**；
  - **三合一库存面板**：`随身 36 格背包` | `共享箱子库存` | `可合成推荐`；
  - **蓝图 2D 剖面画布 + 实时库存差额对照（充足 / 部分 / 缺料）**；
  - **9 项健康体检卡片 + 分级可筛选彩色日志**（`ALL / INFO / WARN / ERROR`）。

### 2. 实体伙伴生存反射 & 自主能力（零额外 MC 物品 / 纯 JS 依赖 / 0 显存）
- **战术生存反射引擎 (`bot/src/reflex.js`)**：零 LLM 毫秒级响应——岩浆/着火脱困（下界自动禁用放水并提醒猪灵金甲）、溺水浮起、苦力怕贴脸闪避+副手举盾、低血量撤退吃高饱和度食物、卡墙脱困看门狗、附近掉落物自动拾取。
- **5 大陪伴性格模式**：`陪玩跟随 (follow)` / `基地管家 (base_keeper)` / `矿洞搭子 (miner)` / `建筑助手 (builder)` / `护卫模式 (guard)`，支持自动睡觉与农田收种。
- **递归自动合成、智能熔炼与自动换装 (`src/craft_planner.py`, `bot/src/crafting.js`, `bot/src/equip.js`)**：复用 MC 26.2 `kb/recipes_index.json`（1,585 条配方），自动解析木板/原木标签与中间产物、优先从共享箱索引取料、自动放工作台、按需选高炉/烟熏炉/熔炉、自动穿戴最优护甲/工具/武器（保留 3 点耐久保护）。
- **结构化长期记忆 + 传送点 + 共享箱索引 (`src/memory_store.py`)**：原子写入 `runtime/memory_store.json`，按中英文关键词相关度注入对话上下文；自动记录 `home` 与 `last_death`；大箱子双格合并去重，建造与合成优先查索引取料。
- **多步计划执行器与可合成推荐 (`src/plan_runner.py`)**：内置 0-LLM 宏任务流程与可恢复重试提示。
- **轻量化森语气泡音效 (`voice_sfx_mode`)**：支持 `Edge-TTS 语音` / `森语气泡音效 (animalese，纯 numpy 合成 0 显存)` / `纯字幕静音` 一键切换。

### 3. 投影与蓝图建造引擎（`.litematic` / `.schem` / 经典预设 / AI 建房）
- 精确解码 Litematica（支持多区域、负 `Size`、跨 64 位无符号整数位压缩方块状态）与 Sponge `.schem`；支持 0°/90°/180°/270° 全朝向旋转（含铁轨 `shape` 与合成器 `orientation`）。
- 双施工模式：**精准伴建**（生电零误差，支持真实扣料与多箱自动取料）与 **纯生存手摆**（零指令寻路放置），内置断点续建。
- 6 套已修复并结构校验的内置蓝图：满级 15 书架附魔台、四联全自动熔炉组、简易全自动甘蔗收割机、防烧毁安全刷石机、单片防溢出分类机模块、温馨橡木斜顶小木屋。
- AI 自然语言建房（隔离会话不污染日常对话，支持参数正则校验）。

### 4. v4.0 深度 Bug 修复与安全加固
- **命令注入与防刷屏**：严格正则校验方块 ID/属性/玩家名，禁止 `chat` 执行斜杠命令，统一命令节流队列（>=125ms）。
- **建造器稳定性**：精确对比方块 `props` 再跳过、消除门/床/双格植物双倍扣料、双层台阶 2 倍扣料、多箱 `try/finally` 防容器句柄泄漏、生存模式防卡自身碰撞箱。
- **后端线程安全与容错**：`audio_stt.py` `_vad_lock`、非阻塞 `agy_brain.py` 超时队列、`audio_tts.py` 打断竞态修复、`config.py` 原子写入 + `.bak` 备份、`panel_server.py` 400/413 与 localhost Origin CSRF 校验、`log_watcher.py` UTF-8 半行缓冲与防回声加固、`mineflayer-auto-eat@5` `minHunger` 与毒食黑名单修复、`scripts/setup.ps1` 引导脚本修复。
- **自动化回归套件**：新增 `tests/test_v4_regression.py`（23 项核心回归测试）。

## 快捷键

| 热键 | 功能 |
| :--- | :--- |
| **`Alt+P`** | 打开 / 唤起独立桌面控制台 |
| **`Alt+V`** | 开启 / 暂停持续收音（按一次随时开口聊，再按静音） |
| **`Alt+X`** | 开启 / 关闭主动搭话（含死亡 / 进度自动接话） |
| **`Alt+C`** | 立刻看一眼屏幕 / 打断当前 AI 语音播报 |

## 快速开始（Windows）

### 前置要求
- Windows 10 / 11 + Python 3.12+ + Node.js 18+ + Java 21+（自动复用 CurseForge 内置 OpenJDK）
- 已安装并登录 Antigravity CLI (`agy`)
- Minecraft Java Edition 26.2 Fabric（自动探测 CurseForge 实例与 `.minecraft`）

### 一键安装

```powershell
git clone https://github.com/Tyusha-cmd/mc-agy-companion.git
cd mc-agy-companion
.\scripts\setup.ps1
```

## 项目结构

```text
mc-agy-companion/
├── AGENTS.md                 # 角色人设、智能看屏规则与 JSON 动作协议
├── assets/
│   ├── skins/                # 原创 64x64 Slim 皮肤与 4 视角影棚预览
│   └── cpm/                  # 双套 CPM v1 .cpmproject 3D 模型（含 10 组动作）
├── bot/src/                  # 纯 JS Mineflayer 伙伴（index/state/body/equip/reflex/combat/crafting/lumberjack/storage/farming/alchemy/elytra/pov/skills/builder）
├── panel/                    # Zero-CDN Airi×Modrinth 控制台 + pov3d.js + vendor/{skinview3d,three}
├── scripts/                  # setup.ps1 / build_3d_skins.py / setup_cpm.py / setup_viaproxy.py / build_mc_kb.py
├── src/                      # main / skin_manager / agent_loop / mc_icons / memory_store / craft_planner / ...
├── tests/                    # test_v4_regression.py (26) / test_v5 (7) / test_v6 (9) / test_v7 (8)
└── tools/                    # mc_kb_lookup.py / mc_save_info.py（严格只读）
```

## License

[MIT](LICENSE)
