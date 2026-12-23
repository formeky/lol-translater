# lol-translater

[English](README.en.md) | 简体中文

LoL 韩服局内聊天翻译小工具（Windows）。只截聊天框那一小块，不注入、不读游戏内存；识别结果做成中韩对照的置顶悬浮窗。

代码注释 / docstring 统一用英文；运行时日志、CLI 提示和模型 prompt 仍是中文。English docs: [README.en.md](README.en.md)。

两套识别方案，改 `config.json` 的 `mode` 切换：

| mode | 流程 | 说明 |
| --- | --- | --- |
| `cloud_ocr_llm`（默认） | 截图 → 云端 OCR → 文本大模型翻译 | OCR 只负责识字；翻译带本局上下文 |
| `vlm_direct` | 截图 → 视觉大模型直接看图并翻译 | 不接 OCR，一步出原文+译文；模型要支持图片输入 |

运行环境：Windows 10/11、Python 3.11+（3.13 上测过）、游戏用无边框/窗口模式（Borderless）。

## 快速开始

```powershell
git clone https://github.com/formeky/lol-translater.git
cd lol-translater
python -m pip install -r requirements.txt
```

API key 推荐走环境变量（新开一个 PowerShell 窗口后设置）：

```powershell
$env:DEEPSEEK_API_KEY = "sk-..."          # 大模型（翻译 / 识图都用它，可在 config 里分开）
$env:BAIDU_OCR_API_KEY = "..."            # 百度 OCR 的 API Key（AK）
$env:BAIDU_OCR_SECRET_KEY = "..."         # 百度 OCR 的 Secret Key（SK）
```

1. 想先看悬浮窗长什么样：`python run.py preview-overlay`（示例数据，不截屏不调 API；`--seconds 10` 可自动关闭）
2. 选聊天区域：`python run.py pick` —— 会**自动把正在运行的对局窗口切到前台并截屏**（所以从桌面/终端跑也可以；需已进入对局、游戏用无边框/窗口模式），拖一个框把左下角聊天消息区框住；框完或 Esc 后自动切回游戏。找不到对局窗口会提示并退出。
3. 检查配置：`python run.py doctor`
4. 启动：`python run.py`（等同 `python run.py run`）

习惯图形界面的话，直接双击仓库根目录的 `start_gui.bat`（或运行 `python run.py gui`）打开控制面板，在面板里点「启动」/「停止」；见下面「可视化控制面板」。

默认热键（`hotkeys` 可改）：

| 热键 | 作用 |
| --- | --- |
| `Ctrl+Alt+H` | 显示 / 隐藏悬浮窗 |
| `Ctrl+Alt+N` | 手动开始新会话（清空本局去重与上下文） |
| `Ctrl+Alt+G` | 进入悬浮窗拖拽移动模式（再按一次取消） |
| `Ctrl+Alt+Q` | 退出（控制面板里是停止翻译，面板保留） |

> 热键用 `GetAsyncKeyState` 轮询（25ms）检测，没有键盘 hook；LoL 占前台时 `RegisterHotKey` 收不到，所以换成轮询，游戏里也能用。

### 可视化控制面板

不想敲命令行：直接双击仓库根目录的 `start_gui.bat`（用 `pythonw` 启动，不弹黑框）；或运行 `python run.py gui`。

面板显示状态（未启动 / 启动中 / 运行中 / 停止中）、当前模式、聊天区域、配置文件路径，还有「启动」「停止」「移动悬浮窗」「复位悬浮窗」「框选聊天区域」「打开 config.json」按钮和一个日志区（保留最近 500 行）。

- 点「启动」：先校验配置，再自动把对局窗口切回前台并启动截屏/识别线程和悬浮窗（找不到对局窗口只警告，仍会启动）。悬浮窗和面板共用同一个 Tk root；每次「启动」都是新会话（去重和上下文清空）。
- 点「停止」或按 `Ctrl+Alt+Q`：只停翻译服务和热键，控制面板保留，可以再次启动。
- 关面板窗口时如果服务在运行，会先确认「停止并退出？」。
- 「框选聊天区域」直接复用全屏选择器（Toplevel，同一 Tk 事件循环），选完写回 `config.json`，不用退出面板。
- **移动悬浮窗**：运行中按 `Ctrl+Alt+G` 或点「移动悬浮窗」进入拖拽模式（临时取消点击穿透，标题变成拖动提示并加高亮边框）；拖到位置松开就把 `overlay.x/y` 写回 `config.json`，立刻恢复点击穿透；拖之前按 `Esc` / 右键 / 再按一次 `Ctrl+Alt+G` 会回到原位。「复位悬浮窗」把 x/y 设成 null（回到聊天框右侧），运行中会立即移动。改 `config.json` 的 `overlay.x/y` 也会热重载。
- 其他热键和命令行 `python run.py` 的启动/退出方式不变。

其他调试命令：

- `python run.py gui`：打开可视化控制面板（同双击 `start_gui.bat`）。
- `python run.py preview-overlay`：**只预览悬浮窗**（示例中韩对照数据，不截屏、不调 API、不需要 region/key）。每 2.5 秒换一帧演示“翻译中 → 译文”“ocr?”标注；`Ctrl+Alt+H` 显隐、`Ctrl+Alt+Q` 退出；加 `--seconds 10` 可 10 秒后自动关闭；`--font-size 24` 临时覆盖字号（不改 config），`--max-lines 2` 临时覆盖条数。预览期间改 `config.json` 的 `overlay.font_size` / `background_opacity` / `text_opacity` / `max_lines` 并保存，最多 2.5 秒自动重载；主程序里每秒看一次 config mtime，这些样式字段改后也会自动重载（其它字段仍需重启）。
- `python run.py capture --out roi.png`：把当前 ROI 存成 PNG，用来确认框得准不准。
- `python run.py once`：对当前屏幕按当前 mode 跑一次识别并打印结果（会真的调 API）。
- `python run.py say "미드 미아"`：测试用——用 SendInput Unicode **模拟键盘**把文字输入对局聊天并回车发送（支持 `\n` 用 Shift+Enter 换行）。LoL 聊天框忽略 Windows 剪贴板，`Ctrl+V` 贴不进外部韩文；这个命令不经过剪贴板，也不用装韩语输入法。聊天输入框已经手动打开（有光标）时加 `--no-enter`；输入框关着就直接 `say`（会先按 Enter 打开）。
- `python run.py doctor`：打印配置、缺哪些 key、屏幕尺寸等。

## 配置（config.json）

`config.json` 已复制自 `config.example.json`，且已加入 `.gitignore`。字段：

| 字段 | 说明 |
| --- | --- |
| `mode` | `cloud_ocr_llm` 或 `vlm_direct` |
| `region` | `[x1, y1, x2, y2]` 屏幕物理像素；`pick` 会写进来 |
| `capture.poll_ms` | 采样的间隔，默认 250ms |
| `capture.band_height` | 只对 ROI 底部这条带子做变化检测；至少覆盖一行文字高度 |
| `capture.bright_threshold` | 亮像素阈值 0–255（聊天字比背景亮）；默认 170，需按截图调 |
| `capture.stable_frames` | 新掩码连续稳定多少帧才触发；默认 2 |
| `capture.min_text_pixels` | 亮像素少于这个数就当作空白（聊天淡出） |
| `capture.min_changed_pixels` | 相对旧稳定掩码，变化像素少于这个数不算新行；默认 250（太小会被聊天淡出/光标闪烁触发，原 12 已调高） |
| `capture.settle_ms` | 触发后等多久再截一次图（等新行渲染完），默认 90ms |
| `capture.fallback_ocr_ms` | 无变化也多少毫秒强制识别一次；0=关闭（默认）。云端 OCR 不建议开太小 |
| `cloud_ocr.provider` | `baidu` / `tencent` / `google` |
| `cloud_ocr.api_key` / `secret_key` | 百度：AK/SK；腾讯：SecretId/SecretKey；Google：只需 api_key |
| `cloud_ocr.region` | 腾讯云地域，默认 `ap-guangzhou`（百度/Google 不用） |
| `cloud_ocr.language_type` | 百度识别语言，默认 `KOR` |
| `cloud_ocr.baidu_mode` | 百度接口档位：`accurate_basic`（默认，高精度版不带坐标，¥0.03/次，个人 1000 次/月免费）或 `accurate`（高精度含位置版，¥0.04/次，个人 500 次/月免费）。本项目的聊天框是单列文本，按返回顺序就够，不需要坐标；想用含位置版就改这个值 |
| `cloud_ocr.endpoint` | 可选，覆盖官方接口地址（优先于 baidu_mode） |
| `cloud_ocr.timeout_s` | OCR 超时秒数 |
| `llm.*` | 文本大模型（OpenAI 兼容 `/chat/completions`）：base_url、api_key、model、temperature、max_tokens、timeout_s、context_lines、max_batch、json_mode |
| `vlm.*` | 识图用的视觉大模型，字段同上（无 max_batch），`context_lines` 控制喂多少旧译文 |
| `overlay.*` | x/y（null 会放聊天框右侧）、width、height、**background_opacity**（背景透明度 0–1，默认 0.55）、**text_opacity**（文字透明度 0–1，默认 1.0）、**max_lines**（最多把最近多少条“消息条目”交给悬浮窗，默认 6；每条含译文+原文。实际显示条数还会被 height/font_size 限制，放不下就只显示最新几条）、font_size、click_through。旧 `opacity` 仅作 background 的 fallback。x/y 可用 `Ctrl+Alt+G` 拖拽修改并热重载 |
| `hotkeys.*` | 四个热键（toggle_overlay / reset_session / move_overlay / quit），语法如 `ctrl+alt+q` |
| `session.idle_reset_minutes` | 这么久没有新行就自动清空会话，默认 20 分钟 |

`env:VAR` 写法会被解析成环境变量；空值/没设置就会报缺少 key。也可以把 key 直接写进 `config.json`（但别提交）。

### 切到「直接大模型识图」

把 `mode` 改成 `vlm_direct`，确认 `vlm.model` 是支持图片输入的模型（例如 `deepseek-flash`、`qwen-vl-*`、豆包视觉模型等），`vlm.base_url` 是其 OpenAI 兼容地址。`vlm.api_key` 默认引用 `env:DEEPSEEK_API_KEY`。

### 换云端 OCR 厂商

- 百度：`provider: baidu`，`api_key`=API Key，`secret_key`=Secret Key；默认 `baidu_mode: accurate_basic` 调用 `通用文字识别（高精度版）`（无坐标，便宜、免费额度更高），带 `language_type=KOR`。要坐标就把 `baidu_mode` 改 `accurate`（`通用文字识别（高精度含位置版）`）。
- 腾讯：`provider: tencent`，`api_key`=SecretId，`secret_key`=SecretKey，`region` 写你的地域；调用 `GeneralAccurateOCR` 并带 `ConfigID=MulOCR`（多语种含韩语）。
- Google：`provider: google`，`api_key`=Vision API key；`TEXT_DETECTION` + `languageHints: [ko]`。

## 工作原理

```
capture thread                 worker thread                         Tk main thread
  grab(region) every 250ms       inbox.get()                            drain ui_queue
  BandChangeDetector.update  ->  OCR / VLM -> Session -> LLM      ->  draw overlay
  stable new mask -> inbox       push snapshot to ui_queue             hotkeys via action_queue
```

1. **只抓 ROI**：`capture.grab(region)` 用 Pillow ImageGrab 抓 `[x1,y1,x2,y2]`，不碰游戏进程。
2. **变化检测**（`detector.py`）：只看 ROI 底部 `band_height` 像素；取 `max(R,G,B) >= bright_threshold` 的二值掩码，hash 后要求连续 `stable_frames` 帧不变才触发。空白（淡出）不触发。背景闪一下的 noise 只会成为 1 帧候选，不会触发。触发后等 `settle_ms` 再截一张给 worker。
3. **模式一 cloud_ocr_llm**（`pipeline.CloudOcrLlmRecognizer`）：云端 OCR 返回行 → `Session.ingest_ocr_lines` 只保留含韩文的行 → 去重 → 未翻译过的行组成 batch，把最近 `llm.context_lines` 条已译行作为上下文 → 文本大模型返回 `{"translations":[{"id":1,"text":"…"}]}` → 对应回 entry → 推给悬浮窗。
4. **模式二 vlm_direct**（`pipeline.VlmDirectRecognizer`）：整块 ROI 的 PNG（data URL）直接发给视觉模型，要求返回 `{"lines":[{"channel":"…","speaker":"…","text":"…","translation":"…"}]}`；按 `text` 去重后入 Session。
5. **同一行只翻一次**（`session.py`）：key 为消息文本的规范化形式——NFKC、去掉空白、把 `ㅋㅋㅋ`/`ㅠㅠㅠ` 这类连续初声压成两个、对 ≥4 字的行做编辑距离模糊匹配（阈值 0.88）。本局内见过的 key 不再进 LLM。重复出现的同一行直接命中已有译文 / 不再请求。新对局用 `Ctrl+Alt+N` 或空闲 20 分钟自动清空。
6. **换行 / 续行合并**（`textnorm.merge_ocr_lines`）：`[频道] 名字 (英雄): ...` 开头的行算新消息；它后面没有这个前缀、又不像系统消息（以 `!`/`습니다`/`합니다` 等结尾）的行会拼回上一条消息的 text 再翻译。所以 Shift+Enter 手动换行和长消息自动折行都只占一条 Entry、一个 `max_lines` 名额。这是启发式；系统提示行保持独立，VLM 的提示词也要求模型把折行合成一条。
   OCR 行可能带 `15:30` 时间戳和空的 `[]` 频道，解析前会剥掉。用 KOR 模式识别到中文行会产生「汉字 + 乱码韩文」；如果**消息正文**里汉字多于韩文就丢掉（频道/英雄名里的汉字不算），避免把中文测试发言当韩文乱翻。只有时间戳+玩家名、没有正文的空行（`20:20 [] truway(누)：`）会直接丢弃；如果模型仍返回 `text` 为空但带 `note`，该条会标成 `skipped` 并在悬浮窗显示 note，不再重试报错。
7. **失败重试**：翻译失败的行保持 pending，attempt 最多 3 次；worker 每 ~2 秒重试一次，错误会显示在悬浮窗标题栏。
8. **上下文**：v1 是本地维护 messages 数组（标准 Chat Completions，天然兼容所有家）。没有接 Responses API 的 `previous_response_id` 那类服务端会话——以后可以把 `llm.py` 的调用层换成它。

## 悬浮窗：Win32 分层窗口 + 独立透明度

`loltrans/overlay.py` 不再用 Tk 控件画界面：Tk root 只 `withdraw()` 后当定时器/消息循环用，悬浮窗是一个自己的 Win32 顶层窗口（`WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT`），用 `UpdateLayeredWindow` 填逐像素 alpha 的 32bpp 位图。

- `overlay_render.render_frame()` 用 Pillow 画 RGBA 帧：圆角背景的 alpha = `background_opacity`；文字画在独立一层、alpha = `text_opacity`，最后 `alpha_composite` 合成。所以背景和文字透明度互不影响。
- 帧内容用签名（entries 的 raw/translation/status/note + error）缓存：**内容没变就直接 return**，不重画也不调 `UpdateLayeredWindow`；隐藏时只标记 dirty，显示时再补画。
- GDI 资源常驻：一个 memory DC + 一个 top-down DIB，尺寸 520×300 时 624KB；每次更新只是 `memmove` 预乘后的 BGRA 再调一次 `UpdateLayeredWindow`。字体对象也 `lru_cache`。没有动画定时器。
- 本机粗测（520×300，示例帧）：预热后一帧渲染约 2–3ms（首帧含字体加载约 10ms），RGBA→预乘 BGRA 约 1.2ms；几秒一次更新，对游戏帧数可忽略。
- 旧 `opacity` 仍兼容：没写 `background_opacity` 时把它当背景透明度用。
- 独立验证：`python run.py preview-overlay`（示例数据）和 `tests/test_overlay_render.py` 的 alpha 断言。

## 已测 / 没测

- `python -X utf8 -m unittest discover -s tests`：71 个测试通过（含 MockTransport 的云端 OCR / LLM / VLM 端到端、悬浮窗预览示例数据结构、RGBA 背景/文字 alpha 独立性和预乘 BGRA 字节序、多行消息续行合并 / 系统消息不误拼、OCR 时间戳和中文噪声过滤、只有时间+名字的空行过滤与「空译文+note」的 skipped 状态、OCR 原始行和 LLM 原始返回的日志、聊天测试集的 schema / 筛选 / 随机间隔 / 发送循环 mock 测试、控制面板的日志队列 / 状态标签测试，以及移动模式的边框/提示帧和默认热键测试）。
- 冒烟：真实截屏 → 触发 → 假识别器 → 分层悬浮窗渲染/显隐 → 退出热键，整条 Application 循环跑通；`preview-overlay` 的实际桌面截图也核对过。
- 已用真实百度 OCR + `deepseek-flash` 在韩服练习模式实测（4K、开了聊天时间戳）：自动识别到韩文行、过滤掉中文测试行，悬浮窗显示「中路MISS」「去大龙，没闪现」，悬浮窗和框选 ROI 都正常。启动时 Tk 隐窗口会短暂抢焦点，`_restore_foreground` 会把焦点还给原窗口（验证过游戏保持前台）。
- 控制面板冒烟：用临时假配置验证了 启动→停止→再启动→停止、`Ctrl+Alt+Q` 只停服务保留面板、运行中关窗确认后停止退出；每次都确认悬浮窗已销毁、capture/worker/hotkeys 线程退出、第二次启动能正常注册热键。也验证了 `pythonw` 无黑框启动、Toplevel 框选（模拟鼠标拖拽）和无对局窗口时的警告路径，以及真实对局（练习模式）前台时面板能正常启动/停止。
- 移动悬浮窗实测（练习模式，游戏在前台）：`Ctrl+Alt+G` 进入移动模式 → 鼠标拖拽 +160,+90 → `overlay.x/y` 写回 config 并恢复点击穿透；Esc 取消（轮询）、改 config 的 x/y 热重载、复位位置都验证过。同时发现 LoL 占前台时 `RegisterHotKey` 收不到 `WM_HOTKEY`，已把 HotkeyManager 改成 25ms `GetAsyncKeyState` 轮询，游戏里也能用。
- 没在排位/大量真实对局里长时间跑；`bright_threshold`、`band_height` 是基于这次 4K/25 号字 HUD 的截图，换分辨率或 HUD 缩放要重选 region 再调。

## 测试集与随机回放

- 数据集：`testdata/lol_match_chat.json` —— 133 条玩家聊天，6 个阶段（开局 / 对线期 / 前期资源 / 中期团战 / 后期决战 / 结束），覆盖 32 类：问候、鼓励、报 Miss、召唤师技能、打野动向、视野、资源计时、团战沟通、推进/撤退、分推、求 Gank、缩写、情绪、全频道、中英混合、中文发言、多行消息等。每条字段：`id / phase / category / channel / lang / expect / text / zh`。`expect=translate` 表示含韩文应翻译；`expect=ignore` 是 12 条纯中文 / 纯英文 / 问号，按现有 Hangul 过滤应跳过；`text` 里的 `\n` 用 Shift+Enter 输入；`channel=all` 的 6 条会加 `/all ` 前缀；`zh` 是给对照看的中文意思（不是让模型翻的）。顶层另有 `description_en / note_en / phase_en / category_en` 英文说明和标签对照。
- 回放脚本：`tools/simulate_chat.py`（和数据集分开）。复用 `loltrans.inject` 的 SendInput Unicode，不需要剪贴板或韩语输入法；每条之间睡 `--min-gap`–`--max-gap` 的随机秒数（默认 2–7s，`--seed` 固定结果），并自动把游戏切前台。开始前聊天输入框要处于关闭状态；若已经按开（有光标）加 `--input-open`（只影响第一条）。

```powershell
python tools/simulate_chat.py --dry-run                    # 只看随机计划，不发送
python tools/simulate_chat.py --limit 20                   # 先试 20 条
python tools/simulate_chat.py --phase 对线期 --seed 42     # 按阶段筛选、可复现
python tools/simulate_chat.py --category 多行消息          # 多行/续行专项
python tools/simulate_chat.py --expect ignore              # 只测应被忽略的中文/英文/问号
python tools/simulate_chat.py --start 30 --limit 10        # 从 id=30 开始
python tools/simulate_chat.py --team-only                  # 不发送 /all（没开所有人频道时用）
```

全量 133 条约 10 分钟随机等待（另加每条约 1.5s 的输入时间），也会产生很多 API 调用，建议先 `--limit 20` 试。`/all` 需要客户端开启所有人频道，没开就加 `--team-only`。

## 调参建议

1. `python run.py capture --out roi.png` 打开看：应完整框住聊天消息区（含底部常驻的一两行）；别把太多 HUD/输入框带进去。
2. `python run.py once`：看 OCR 文本和翻译是否正常。OCR 原文可在输出里看到。
3. 从不触发：调低 `bright_threshold`（如 140–150）、加大 `band_height` 到一行多高、把 `stable_frames` 调成 1 试试。游戏里的聊天字颜色和 HUD 缩放都影响这个。
4. 触发太频繁（云端 OCR 花费高）：调高 `stable_frames` 到 3、提高 `min_changed_pixels`、加大 `poll_ms`；把 `fallback_ocr_ms` 保持 0。
5. 悬浮窗位置/大小：`overlay.x/y/width/height`；`x`/`y` 为 null 时自动放聊天框右侧；`click_through` 默认 true（鼠标点击穿透，不挡操作）。

## 隐私/合规

- 不注入、不 hook、不读游戏内存，只对屏幕 ROI 截图——和录屏软件同一类读屏。
- 但截图（或 OCR 文本）会发给**你配置的**云端 OCR / 大模型；聊天内容可能包含个人信息，请知情后使用。
- 每次 OCR 的原始行（`OCR raw lines (N): [...]`）和大模型原始返回（`LLM raw response (model): {...}`）会以 INFO 打到控制台日志，里面会包含聊天内容；不想留就别把终端输出存盘。Session 本身仍只在内存里。`config.json` 在 `.gitignore` 里，API key 优先放环境变量。
- 这个项目与 Riot / Overwolf 无关，不是官方工具。

## 目录

```
run.py                     CLI 入口（run / gui / pick / capture / once / say / doctor）
start_gui.bat              双击启动控制面板（pythonw，无 console）
loltrans/gui.py             Tkinter/ttk 控制面板（启动/停止、框选、日志）
testdata/lol_match_chat.json  聊天测试集（133 条，6 阶段 / 32 类）
tools/simulate_chat.py     测试集随机间隔回放脚本（SendInput Unicode 写进聊天框）
loltrans/inject.py         SendInput Unicode 键盘事件（say / 回放脚本共用）
config.example.json        默认配置（可复制的模板）
loltrans/config.py         默认值、env: 解析、缺失项检查
loltrans/capture.py        ROI 截屏、PNG data URL、DPI 感知
loltrans/detector.py       底部亮色文字掩码 + 稳定帧变化检测
loltrans/textnorm.py       韩文检测、聊天行解析、规范化和模糊相似
loltrans/session.py        本局 transcript、去重缓存、上下文
loltrans/ocr.py            百度 / 腾讯 / Google Vision 云端 OCR
loltrans/llm.py            OpenAI 兼容客户端、提示词、JSON 解析
loltrans/pipeline.py       两套识别方案 + build_recognizer(cfg)
loltrans/overlay.py        Win32 分层窗口（UpdateLayeredWindow、逐像素 alpha、点击穿透）
loltrans/overlay_render.py Pillow RGBA 帧渲染（背景/文字独立透明度、预乘 BGRA）
loltrans/hotkeys.py        GetAsyncKeyState 轮询全局热键（游戏前台也生效）
loltrans/region_picker.py  拖拽框选 ROI（自动激活 LoL 对局窗口）
loltrans/app.py            线程、队列、重试、热键绑定
tests/                     unittest（全部离线 mock）
```

## 现在没做的

- 本地 Windows OCR 模式（这次按需求只做两套云端方案；以后可在 `pipeline.py` 加一个 adapter）。
- 自动识别聊天框位置（现在用 `pick` 手动框）。
- 服务端会话（Responses API `previous_response_id` 等）。
- 非韩文行（纯英文/数字）不翻译也不入 Session。
- 系统托盘图标（控制面板最小化即可；要托盘得引入 pystray 等依赖）。

