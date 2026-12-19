# MC AGY Companion v3.0

> 基于 **Antigravity CLI (`agy`)** + **Zero-CDN 独立桌面控制台（360° 3D 皮肤 + 蓝图建造层剖面预览）** + **`.litematic` / `.schem` / AI 自然语言双模式建造引擎** + **MC 26.2 实体陪玩（ViaProxy + Mineflayer，零额外物品）** + **CPM 3D 立体皮肤** + **SenseVoice-Small (CPU 离线语音)** 的 Minecraft 26.2 全能陪玩搭子。

![Control Panel Preview](assets/panel_preview.png)

![Blueprint Builder Preview](assets/builder_preview.png)

![HUD Preview](assets/hud_preview.png)

## v3.0 核心亮点

- **投影与蓝图建造引擎（`.litematic` / `.schem` / 经典预设 / AI 建房）**：
  - **精确 Litematica 解码**：完整支持多区域、负 `Size` 尺寸与跨 64 位无符号整数位压缩方块状态（全部朝向、上下半砖、中继器档位、活板门开关、含水属性），自动计算中文材料清单并渲染**互动式 2D 层剖面 Canvas（含整栋建筑底图幽灵轮廓 + 悬停查方块中文名 + 0°/90°/180°/270° 旋转）**；
  - **双施工模式**：**精准伴建**（生电机器 100% 零误差，支持可选「扣除真实材料」并自动去箱子取料 / 缺料暂停提醒）与 **纯生存手摆**（零指令寻路放置）；自带 **断点续建** (`runtime/build_job.json`)；
  - **6 套已校验内置蓝图**：满级 15 书架附魔台、四联全自动熔炉组、简易全自动甘蔗收割机、防烧毁安全刷石机、单片防溢出分类机模块、温馨橡木斜顶小木屋；
  - **AI 自然语言建房**：口头或输入框描述常规建筑（如“9×9 樱花木凉亭”），自动编译成结构化蓝图并预览材料后开建。
- **全项健康体检与稳定性加固**：修复实体自发言回声死循环、HUD 开关真实隐藏/显示、麦克风断线自动重连与 TTS 尾音防误触发、护卫 14 格牵引绳、局域网权限中文提示及局域网端口自动同步。
- **独立毛玻璃桌面控制台（`Alt+P`）**：本地 Zero-CDN HTTP 后端 + Edge/Chrome `--app=` 无边框独立窗口；集成 **360° 可拖拽 CSS3D 角色舞台**、影棚四视图、实时 **36 格中文背包与装备**、多步任务时间轴、模型/频率/音色热切换、**备用 API 配置与一键测速**、8 项健康体检与缓存命中遥测。
- **智能省流看屏模式（Smart Vision）**：
  - **离线独玩时**：按频率截屏看你的屏幕陪聊；
  - **实体联机时**：自动暂停周期截屏，改用实体 3D 坐标 / 血量 / 周围怪物 / 背包感知，大幅节省 AGY 额度！
  - 随时按 **`Alt+C`** 或说「看屏幕」仍可临时看一眼画面。
- **真·进游戏陪你开荒（零额外自定义物品/方块）**：
  - 单人档点「对局域网开放」后自动识别端口；通过 **ViaProxy 3.5.1** 无损桥接 MC 26.2 ↔ Mineflayer；
  - 支持：跟随、传送到身边、挖矿、砍树补苗、自动插火把、怪物护卫、钓鱼、存箱子、递物品、晚上睡觉、基础合成与 0ms 短指令快路由（不耗 LLM 额度）。
- **CPM 3D 立体皮肤 + 10 组表情动作**：
  - 内置两套原创 64×64 Slim 皮肤与合法 CPM v1 `.cpmproject`（薄荷少女 3D / 星空裙 3D），支持原版 2D 皮肤回退；
  - 纯外观模组，不往存档写入任何自定义方块或物品。
- **直接复用 Antigravity 账号与 AGY 额度 + 备用 API 回退链**：默认 `Gemini Helium (Medium)`，常驻 `stream-json` 长对话高缓存命中；可选配置 DeepSeek / 智谱 GLM / Gemini API / Ollama 作为 AGY 异常时的自动回退。
- **零显存占用离线中文语音**：本地 **Sherpa-ONNX SenseVoice-Small (INT8, CPU)** + **Silero VAD** + **Edge-TTS** + 说话打断（Barge-in）+ **0ms 本地事件搭话**。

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

## 日常使用

1. 双击桌面 **`启动MC陪玩`**（自动拉起桌面控制台 + 游戏内玻璃拟态 HUD，启动**默认静音**）。
2. 想让她**进游戏一起玩**：在存档内按 `Esc → 对局域网开放`，控制台会自动识别端口，点击右上角 **`一键连接实体伙伴`** 即可（默认自动开启智能省流，不再定时截屏）。
3. **3D 皮肤生效方式**：已自动安装官方 `CustomPlayerModels-Fabric-26.2` 模组；可在控制台左侧下载 `xiaoyi_mint_3d.cpmproject` 或 `xiaoyi_starry_3d.cpmproject` 并在游戏内 CPM 编辑器导入，或一键切回原版 2D 皮肤。

## 项目结构

```text
mc-agy-companion/
├── AGENTS.md                 # 角色人设、智能看屏规则与 JSON 动作协议
├── assets/
│   ├── skins/                # 原创 64x64 Slim 皮肤与 4 视角影棚预览
│   └── cpm/                  # 双套 CPM v1 .cpmproject 3D 模型（含 10 组动作）
├── bot/                      # 纯 JS Mineflayer 实体伙伴 + 双模式蓝图施工器（零额外物品）
├── panel/                    # Zero-CDN 独立毛玻璃控制台前端（含 CSS3D 角色舞台 + 2D 层剖面画布）
├── scripts/                  # setup.ps1 / build_3d_skins.py / setup_cpm.py / setup_viaproxy.py / build_mc_kb.py
├── src/                      # main.py / schematic_parser.py / blueprint_presets.py / nl_architect.py / bot_bridge.py / ...
└── tools/                    # mc_kb_lookup.py / mc_save_info.py（严格只读）
```

## License

[MIT](LICENSE)
