# MC AGY Companion

> 基于 **Antigravity CLI (`agy`)** + **SenseVoice-Small (CPU 离线语音)** + **Edge-TTS** + **Win32 玻璃拟态穿透 HUD** 的 Minecraft 实时看屏语音陪玩搭子。

![HUD Preview](assets/hud_preview.png)

## 亮点特性

- **直接复用 Antigravity 账号与 AGY 额度**：通过官方 `agy` CLI 常驻 `stream-json` 单进程长对话（支持上下文缓存），无需额外 API Key，默认 `Gemini Helium (Medium)`。
- **零显存占用离线中文语音**：本地 **Sherpa-ONNX SenseVoice-Small (INT8, CPU)** + **Silero VAD**，识别一句仅 ~100 ms、0 MB 显存占用，不抢光影帧率；自带说话打断（Barge-in）和情绪识别。
- **全量自然语言热调节**：不用切屏改配置，直接张嘴或在 MC 聊天框里就能调整**主动看屏频率 / 模型 / 思考强度 / 人设性格 / 语音声线**。
- **Win32 `UpdateLayeredWindow` 玻璃拟态穿透 HUD**：2× 超采样抗锯齿圆角、高斯投影、呼吸状态灯 / 思考动画点 / 播报音波均衡器、RPG 角色对话字幕卡与 `[Alt+C]` 键帽提示，100% 鼠标穿透、不抢游戏焦点。
- **MC 26.2 全知搭子（严格只读）**：自动从本机游戏 Jar 与语言索引提取全量中文译名、配方、进度、附魔和已装模组清单；内置只读存档解析器（兼容 MC 26.x 拆分 `.dat` 结构），绝不写入任何存档文件。
- **隐私护栏**：自动看屏仅在 Minecraft 窗口处于前台时截屏；切去微信/浏览器自动暂停。

## 快速开始（Windows）

### 前置要求
- Windows 10 / 11 + Python 3.12+
- 已安装并登录 [Antigravity CLI (`agy`)](https://antigravity.google/docs/getting-started)（确保 `agy login --status` 为已登录状态）
- Minecraft Java Edition（支持 CurseForge 实例与 `.minecraft` 自动探测，适配 MC 26.x 新版存档结构）

### 一键安装

```powershell
git clone https://github.com/Tyusha-cmd/mc-agy-companion.git
cd mc-agy-companion
.\scripts\setup.ps1
```

脚本会自动创建 `.venv`、安装依赖、下载 SenseVoice INT8 + Silero VAD、生成本机 MC 知识库并在桌面创建 **`启动MC陪玩`** 快捷方式。

## 日常使用

1. 双击桌面 **`启动MC陪玩`**（无黑框后台运行，启动**默认静音**；排查问题可运行 `start_mc_companion_debug.bat`）。
2. 右上角出现玻璃拟态状态胶囊后，进游戏按 **`Alt+V`** 开始持续语音聊天；也可以直接在 **MC 聊天框正常打字**（无需任何关键词前缀，自动忽略 `/` 指令）。
3. 玩完右键右下角系统托盘图标点「退出」。

### 快捷键

| 热键 | 功能 |
| :--- | :--- |
| **`Alt+V`** | 一键开关持续收音（按一次随时开口聊，再按一次静音暂停；避开 NVIDIA 默认 `Alt+Z`） |
| **`Alt+X`** | 开关主动看屏搭话（含死亡 / 进度自动接话） |
| **`Alt+C`** | 立刻看一眼屏幕 / 打断当前 AI 语音播报 |

### 自然语言指令示例

默认已开启**高频主动看屏（20 秒）**，你可以随时开口或打字调整：

- **频率**：`改成高频 20 秒` / `改中频 60 秒` / `改低频` / `先别主动说话`
- **模型 / 思考强度**：`思考拉到 High` / `切 Neon 帮我算红石` / `切回 Helium Medium`
- **性格 / 声线**：`温柔点` / `正经生电模式` / `换个冷静女声` / `换男声` / `恢复损友模式`

## 项目结构

```text
mc-agy-companion/
├── AGENTS.md                 # 陪玩角色人设、工具调用与 JSON 控制协议
├── config.example.json       # 默认配置模板（留空路径自动探测）
├── scripts/
│   ├── build_mc_kb.py        # 从本机 MC Jar 与语言索引构建中文知识库
│   ├── make_icon.py          # 生成托盘与快捷方式图标
│   └── setup.ps1             # 一键初始化脚本
├── src/
│   ├── agy_brain.py          # agy CLI stream-json 常驻对话适配器
│   ├── audio_stt.py          # SenseVoice-Small + Silero VAD 离线语音识别
│   ├── audio_tts.py          # Edge-TTS 流式打断播报与合成提示音
│   ├── capture.py            # Win32 前台隐私保护截图与帧差检测
│   ├── config.py             # 配置持久化与实例路径自动探测
│   ├── hotkeys.py            # Win32 原生全局热键
│   ├── hud.py                # UpdateLayeredWindow 2x 玻璃拟态穿透 HUD
│   ├── log_watcher.py        # MC latest.log 监听（全量聊天/死亡/进度）
│   ├── main.py               # 主协调器与自检入口 (--self-test)
│   └── tray.py               # pystray 系统托盘菜单
└── tools/
    ├── mc_kb_lookup.py       # 本地中文知识库检索 CLI
    └── mc_save_info.py       # 严格只读存档解析器（兼容 MC 26.x 拆分 .dat）
```

## License

[MIT](LICENSE)
