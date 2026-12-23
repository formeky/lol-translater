# lol-translater

[简体中文](README.md) | English

A small in-game chat translator for League of Legends on the Korean server (Windows). It only screenshots the tiny chat box region — no injection, no reading game memory — and shows the recognized text as a topmost Chinese/Korean bilingual overlay.

Source comments and docstrings are in English; runtime logs, CLI text and model prompts are still Chinese.

There are two recognition modes; switch with `mode` in `config.json`:

| mode | Flow | Notes |
| --- | --- | --- |
| `cloud_ocr_llm` (default) | screenshot → cloud OCR → text LLM translation | OCR only reads text; translation uses per-match context |
| `vlm_direct` | screenshot → vision LLM reads the image and translates | No OCR adapter; one step returns original + translation; the model must accept image input |

Requirements: Windows 10/11, Python 3.11+ (tested on 3.13), and the game in Borderless or Windowed mode.

## Quick start

```powershell
git clone https://github.com/formeky/lol-translater.git
cd lol-translater
python -m pip install -r requirements.txt
```

API keys are best kept in environment variables (set them in a new PowerShell window):

```powershell
$env:DEEPSEEK_API_KEY = "sk-..."          # LLM (translation and vision; can be configured separately in config)
$env:BAIDU_OCR_API_KEY = "..."            # Baidu OCR API Key (AK)
$env:BAIDU_OCR_SECRET_KEY = "..."         # Baidu OCR Secret Key (SK)
```

1. To preview the overlay first: `python run.py preview-overlay` (sample data; no screenshot, no API calls; `--seconds 10` auto-closes it).
2. Pick the chat region: `python run.py pick` — it **automatically brings the running game window to the foreground and takes the screenshot** (so it also works when launched from the desktop/terminal; you need to be in a match and use Borderless/Windowed mode). Drag a rectangle around the bottom-left chat message area; after releasing or pressing Esc it switches back to the game. If no game window is found it reports that and exits.
3. Check the config: `python run.py doctor`
4. Run it: `python run.py` (same as `python run.py run`)

If you prefer a GUI, double-click `start_gui.bat` in the repository root (or run `python run.py gui`) and use the 启动 / 停止 buttons there; see “GUI control panel” below.

Default hotkeys (change them in `hotkeys`):

| Hotkey | Action |
| --- | --- |
| `Ctrl+Alt+H` | Show / hide the overlay |
| `Ctrl+Alt+N` | Start a new session manually (clears this match's dedupe and context) |
| `Ctrl+Alt+G` | Enter overlay drag-to-move mode (press again to cancel) |
| `Ctrl+Alt+Q` | Quit (in the control panel: stop translation and keep the panel) |

> Hotkeys are detected by polling `GetAsyncKeyState` every 25 ms (no keyboard hook); League swallows `RegisterHotKey`/`WM_HOTKEY` while it holds foreground focus, so polling also makes them work in-game.

### GUI control panel

No CLI needed: double-click `start_gui.bat` in the repository root (starts with `pythonw`, no console window), or run `python run.py gui`.

The panel shows the state (not started / starting / running / stopping), current mode, chat region and config path, with buttons **启动** (Start), **停止** (Stop), **移动悬浮窗** (Move overlay), **复位悬浮窗** (Reset position), **框选聊天区域** (Pick region) and **打开 config.json** (Open config), plus a log pane (last 500 lines).

- **启动**: validates the config, brings the game window back to the foreground, then starts the capture/worker threads and the overlay (if no game window is found it only warns and still starts). The overlay and the panel share one Tk root; every Start is a fresh session (dedupe + context cleared).
- **停止** or `Ctrl+Alt+Q` stops the translation service and hotkeys but keeps the panel open so you can start again.
- Closing the panel while the service runs first asks “停止并退出？” and then stops and exits.
- **框选聊天区域** reuses the fullscreen picker as a Toplevel on the same Tk event loop and writes the selection back to `config.json` without leaving the panel.
- **Move overlay** (`移动悬浮窗`): while running, press `Ctrl+Alt+G` or click the button to enter drag mode (click-through is temporarily disabled; the header changes to a drag hint and an accent border appears). Drag the overlay and release to write `overlay.x/y` back to `config.json` and restore click-through; press `Esc`, right-click, or `Ctrl+Alt+G` again before dragging to cancel and restore the original position. **Reset position** (`复位悬浮窗`) sets x/y to null (auto: right of the chat box) and moves immediately while running. Editing `overlay.x/y` in `config.json` hot-reloads too.
- All other hotkeys and the CLI (`python run.py`) start/quit behavior are unchanged.

Other debug commands:

- `python run.py gui`: open the GUI control panel (same as double-clicking `start_gui.bat`).
- `python run.py preview-overlay`: **preview the overlay only** (canned Chinese/Korean sample data; no screenshot, no API calls, no region/key required). It switches frames every 2.5 s to demonstrate “translating → translation” and the “ocr?” annotation; `Ctrl+Alt+H` toggles visibility, `Ctrl+Alt+Q` quits. `--seconds 10` closes after 10 s; `--font-size 24` temporarily overrides the font size (without changing config); `--max-lines 2` overrides the entry count. While previewing, editing and saving `overlay.font_size` / `background_opacity` / `text_opacity` / `max_lines` in `config.json` hot-reloads within 2.5 s. The main app checks config mtime once per second and hot-reloads these style fields too (other fields still need a restart).
- `python run.py capture --out roi.png`: save the current ROI as a PNG to verify the region is correct.
- `python run.py once`: run one recognition pass on the current screen with the current mode and print the result (this does call APIs).
- `python run.py say "미드 미아"`: for testing — uses SendInput Unicode to **simulate the keyboard**, types text into in-game chat and presses Enter (supports `\n` via Shift+Enter). LoL's chat ignores the Windows clipboard, so `Ctrl+V` cannot paste Korean copied from outside; this command bypasses the clipboard and needs no Korean IME. If the chat input is already open (cursor visible), add `--no-enter`; otherwise just use `say` (it presses Enter first to open the input).
- `python run.py doctor`: print config, missing keys, screen size, and so on.

## Configuration (config.json)

`config.json` is copied from `config.example.json` and is in `.gitignore`. Fields:

| Field | Description |
| --- | --- |
| `mode` | `cloud_ocr_llm` or `vlm_direct` |
| `region` | `[x1, y1, x2, y2]` in screen physical pixels; written by `pick` |
| `capture.poll_ms` | Sampling interval, default 250 ms |
| `capture.band_height` | Only this bottom band of the ROI is used for change detection; at least one text line tall |
| `capture.bright_threshold` | Brightness threshold 0–255 (chat text is brighter than the background); default 170, tune against your screenshot |
| `capture.stable_frames` | How many consecutive frames the new mask must stay stable before triggering; default 2 |
| `capture.min_text_pixels` | Fewer bright pixels than this counts as blank (chat fading out) |
| `capture.min_changed_pixels` | A change with fewer differing pixels than this (vs. the old stable mask) does not count as a new line; default 250 (too small gets triggered by chat fade/cursor blink; it used to be 12) |
| `capture.settle_ms` | Delay after a trigger before taking the frame sent to the worker (lets the new line finish rendering); default 90 ms |
| `capture.fallback_ocr_ms` | Force a recognition every N ms even without changes; 0 = off (default). Not recommended to make this small with cloud OCR |
| `cloud_ocr.provider` | `baidu` / `tencent` / `google` |
| `cloud_ocr.api_key` / `secret_key` | Baidu: AK/SK; Tencent: SecretId/SecretKey; Google: only `api_key` |
| `cloud_ocr.region` | Tencent Cloud region, default `ap-guangzhou` (not used by Baidu/Google) |
| `cloud_ocr.language_type` | Baidu recognition language, default `KOR` |
| `cloud_ocr.baidu_mode` | Baidu endpoint tier: `accurate_basic` (default, high-precision without boxes, ¥0.03/call, 1000 free calls/month for individuals) or `accurate` (high-precision with locations, ¥0.04/call, 500 free calls/month for individuals). The chat box here is a single column of text, so result order is enough and locations are unnecessary; change this value if you prefer the location version |
| `cloud_ocr.endpoint` | Optional override for the official endpoint (takes precedence over baidu_mode) |
| `cloud_ocr.timeout_s` | OCR timeout in seconds |
| `llm.*` | Text LLM (OpenAI-compatible `/chat/completions`): base_url, api_key, model, temperature, max_tokens, timeout_s, context_lines, max_batch, json_mode |
| `vlm.*` | Vision LLM for direct image reading; same fields as `llm.*` (no max_batch). `context_lines` controls how many old translations are provided as context |
| `overlay.*` | x/y (null = place right of the chat box), width, height, **background_opacity** (0–1, default 0.55), **text_opacity** (0–1, default 1.0), **max_lines** (how many recent “message entries” to hand to the overlay, default 6; each entry has translation + original. The actual number shown is also limited by height/font_size, and only the newest entries that fit are shown), font_size, click_through. The old `opacity` is accepted as a fallback for background_opacity. x/y can be changed by dragging with `Ctrl+Alt+G` and hot-reloads |
| `hotkeys.*` | Four hotkeys (toggle_overlay / reset_session / move_overlay / quit), syntax e.g. `ctrl+alt+q` |
| `session.idle_reset_minutes` | Auto-clear the session after this many minutes without new lines; default 20 |

`env:VAR` references are resolved from environment variables; an empty or unset variable is reported as a missing key. Keys can also be written directly into `config.json` (but don't commit it).

### Switching to direct vision-model recognition

Set `mode` to `vlm_direct` and make sure `vlm.model` accepts image input (for example `deepseek-flash`, `qwen-vl-*`, Doubao vision models, etc.), with `vlm.base_url` pointing at its OpenAI-compatible endpoint. `vlm.api_key` references `env:DEEPSEEK_API_KEY` by default.

### Switching cloud OCR providers

- Baidu: `provider: baidu`, `api_key`=API Key, `secret_key`=Secret Key. The default `baidu_mode: accurate_basic` calls “General Text Recognition (high precision)” (no locations, cheaper, larger free quota) with `language_type=KOR`. For locations, set `baidu_mode` to `accurate` (“high precision with location”).
- Tencent: `provider: tencent`, `api_key`=SecretId, `secret_key`=SecretKey, `region`=your region; calls `GeneralAccurateOCR` with `ConfigID=MulOCR` (multilingual including Korean).
- Google: `provider: google`, `api_key`=Vision API key; `TEXT_DETECTION` + `languageHints: [ko]`.

## How it works

```
capture thread                 worker thread                         Tk main thread
  grab(region) every 250ms       inbox.get()                            drain ui_queue
  BandChangeDetector.update  ->  OCR / VLM -> Session -> LLM      ->  draw overlay
  stable new mask -> inbox       push snapshot to ui_queue             hotkeys via action_queue
```

1. **Capture only the ROI**: `capture.grab(region)` uses Pillow ImageGrab on `[x1,y1,x2,y2]` and never touches the game process.
2. **Change detection** (`detector.py`): looks only at the bottom `band_height` pixels of the ROI; builds a binary mask of `max(R,G,B) >= bright_threshold`, hashes it, and triggers only when the new mask stays unchanged for `stable_frames` consecutive frames. Blank (faded-out) does not trigger. A one-frame background flicker is only a candidate and does not fire. After triggering, it waits `settle_ms` and grabs a fresh frame for the worker.
3. **Mode 1: cloud_ocr_llm** (`pipeline.CloudOcrLlmRecognizer`): cloud OCR lines → `Session.ingest_ocr_lines` keeps only lines containing Hangul → dedupe → untranslated lines form a batch; the latest `llm.context_lines` translated lines are passed as context → text LLM returns `{"translations":[{"id":1,"text":"…"}]}` → map back to entries → push to the overlay.
4. **Mode 2: vlm_direct** (`pipeline.VlmDirectRecognizer`): the whole ROI as a PNG data URL is sent to the vision model, which must return `{"lines":[{"channel":"…","speaker":"…","text":"…","translation":"…"}]}`; lines are deduplicated by `text` and added to the Session.
5. **Translate each line once** (`session.py`): the key is the normalized message text — NFKC, strip whitespace, collapse jamo runs like `ㅋㅋㅋ`/`ㅠㅠㅠ` to two, and fuzzy edit-distance matching for lines ≥4 chars (threshold 0.88). Keys already seen in this match are not sent to the LLM again; repeated lines hit the existing translation / trigger no request. Start a new match with `Ctrl+Alt+N` or automatically after 20 idle minutes.
6. **Wrapped / continuation merging** (`textnorm.merge_ocr_lines`): a line starting with `[channel] Name (Champion): ...` is a new message; following lines without this prefix that don't look like system messages (ending in `!`/`습니다`/`합니다`, etc.) are appended to the previous message's text before translation. So both Shift+Enter manual newlines and long-message auto-wrap occupy one Entry and one `max_lines` slot. This is heuristic; system lines stay separate, and the VLM prompt also asks the model to merge wrapped lines into one.
   OCR lines may carry `15:30` timestamps and an empty `[]` channel; both are stripped before parsing. Recognizing Chinese text with the KOR model produces “Han characters + garbled Hangul”; if **the message body** contains more Han characters than Hangul it is dropped (Han inside the channel/champion prefix does not count), avoiding translating Chinese test messages as Korean. A header-only line with just a timestamp + player name (`20:20 [] truway(누)：`) is dropped. If the model still returns an empty `text` with a `note`, the entry is marked `skipped` and the overlay shows the note instead of retrying and raising errors.
7. **Failure retries**: failed translations stay pending, up to 3 attempts; the worker retries about every 2 seconds, and errors are shown in the overlay header.
8. **Context**: v1 keeps a local `messages` array (standard Chat Completions, compatible with any vendor). It does not use Responses API server-side sessions such as `previous_response_id`; the call layer in `llm.py` can be swapped for one later.

## Overlay: Win32 layered window + independent opacities

`loltrans/overlay.py` no longer draws its UI with Tk widgets: the Tk root is withdrawn and only used for timers/message loop. The overlay is its own top-level Win32 window (`WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT`), filled through `UpdateLayeredWindow` with a per-pixel-alpha 32bpp bitmap.

- `overlay_render.render_frame()` draws an RGBA frame with Pillow: rounded background alpha = `background_opacity`; text is drawn on its own layer with alpha = `text_opacity`, then composited with `alpha_composite`. Background and text opacity are therefore independent.
- Frame content is cached by signature (entry raw/translation/status/note + error): **if nothing changes it returns immediately**, without redrawing or calling `UpdateLayeredWindow`; while hidden it only sets a dirty flag and redraws when shown.
- GDI resources are persistent: one memory DC + one top-down DIB (624 KB at 520×300); each update is just `memmove` of premultiplied BGRA followed by one `UpdateLayeredWindow`. Font objects are also `lru_cache`d. No animation timer.
- Rough local timing (520×300 sample frame): ~2–3 ms per frame after warm-up (about 10 ms for the first frame including font loading), RGBA→premultiplied BGRA ~1.2 ms; with an update every few seconds this is negligible for game frame rate.
- The old `opacity` is still accepted as a fallback for `background_opacity` when the latter is absent.
- Independent checks: `python run.py preview-overlay` (sample data) and the alpha assertions in `tests/test_overlay_render.py`.

## Tested / not tested

- `python -X utf8 -m unittest discover -s tests`: 71 tests pass (including MockTransport end-to-end cloud OCR / LLM / VLM, overlay preview sample data, RGBA background/text alpha independence and premultiplied BGRA byte order, wrapped-message merging / no false merging of system messages, OCR timestamps and Chinese-noise filtering, header-only line filtering and the empty-translation-with-note `skipped` state, logging of raw OCR lines and LLM responses, chat dataset schema / filters / random gaps / send-loop mock tests, the control panel's log-queue / state-label tests, and the move-mode frame/hint and default-hotkey tests).
- Smoke test: real screen capture → trigger → fake recognizer → layered overlay render/show/hide → quit hotkey ran through the whole Application loop; the actual desktop screenshot of `preview-overlay` was also checked.
- Real Baidu OCR + `deepseek-flash` were tested in a Korean-server practice game (4K, with chat timestamps enabled): Korean lines were recognized, Chinese test lines were filtered, and the overlay showed “中路MISS” and “去大龙，没闪现”; both the overlay and picked ROI worked. Starting the app makes Tk's hidden root briefly steal focus; `_restore_foreground` gives focus back to the previous window (verified the game stayed in front).
- Control panel smoke test (temporary dummy config): Start → Stop → Start → Stop, `Ctrl+Alt+Q` stopping the service while keeping the panel, and closing after confirming while running. Each stop confirmed the overlay window was destroyed, capture/worker/hotkeys threads exited, and a second start could start again. Also checked `pythonw` launch without a console, the Toplevel picker with a simulated drag, the no-game warning path, and starting/stopping while a real game (practice tool) held the foreground.
- Overlay move-mode test (practice game in the foreground): `Ctrl+Alt+G` entered move mode → a mouse drag of +160,+90 px wrote `overlay.x/y` to config and restored click-through; Esc cancel (polling), live x/y reload from config, and Reset position were also verified. Also found that `RegisterHotKey`/`WM_HOTKEY` gets no events while LoL holds foreground focus, so HotkeyManager now polls `GetAsyncKeyState` every 25 ms and hotkeys work in-game too.
- Not run for long stretches in ranked or many real matches; `bright_threshold` and `band_height` are based on this 4K / 25 px HUD screenshot. Re-pick the region and tune them if resolution or HUD scale changes.

## Test set and random replay

- Dataset: `testdata/lol_match_chat.json` — 133 player chat messages across 6 phases (开局 / 对线期 / 前期资源 / 中期团战 / 后期决战 / 结束) and 32 categories: greetings, encouragement, MISS calls, summoner spells, jungle tracking, vision, objective timers, team-fight comms, push/retreat, split push, Gank requests, abbreviations, emotions, all-chat, mixed Korean/English, Chinese messages, multiline messages, and more. Each message has `id / phase / category / channel / lang / expect / text / zh`. `expect=translate` means it contains Korean and should be translated; `expect=ignore` is the 12 pure-Chinese / pure-English / question-mark lines that the Hangul filter should skip; `\n` in `text` is typed with Shift+Enter; the 6 `channel=all` messages get a `/all ` prefix; `zh` is a Chinese reference meaning for humans (not something the model translates). Top-level `description_en`, `note_en`, `phase_en` and `category_en` add English metadata and label translations.
- Replay script: `tools/simulate_chat.py` (separate from the dataset). It reuses `loltrans.inject`'s SendInput Unicode (no clipboard or Korean IME needed), sleeps a random `--min-gap`–`--max-gap` seconds between messages (default 2–7 s; `--seed` makes it reproducible), and brings the game to the foreground. Before starting, the chat input must be closed; if you already opened it (cursor visible), add `--input-open` (affects only the first message).

```powershell
python tools/simulate_chat.py --dry-run                    # show the random plan only, do not send
python tools/simulate_chat.py --limit 20                   # try 20 messages first
python tools/simulate_chat.py --phase 对线期 --seed 42     # filter by phase (Chinese label), reproducible
python tools/simulate_chat.py --category 多行消息          # multiline/continuation messages only
python tools/simulate_chat.py --expect ignore              # only Chinese/English/question-mark lines that should be ignored
python tools/simulate_chat.py --start 30 --limit 10        # start from id=30
python tools/simulate_chat.py --team-only                  # do not send /all (when all-chat is disabled)
```

The full 133 messages need about 10 minutes of random waits (plus about 1.5 s of typing time per message) and cause many API calls — start with `--limit 20`. `/all` requires all-chat to be enabled in the client; otherwise add `--team-only`. Phase/category labels and `--phase`/`--category` filter values are the Chinese strings in the dataset.

## Tuning tips

1. `python run.py capture --out roi.png` and look: the region should cover the whole chat message area (including the bottom persistent one or two lines); don't include too much HUD or the input box.
2. `python run.py once`: check that OCR text and translation look right. The raw OCR text is visible in the output/log.
3. Never triggering: lower `bright_threshold` (e.g. 140–150), increase `band_height` to a bit over one text line, or try `stable_frames` 1. Chat text color and HUD scale in the game also matter.
4. Triggering too often (costly cloud OCR): raise `stable_frames` to 3, increase `min_changed_pixels`, increase `poll_ms`; keep `fallback_ocr_ms` at 0.
5. Overlay position/size: `overlay.x/y/width/height`; when `x`/`y` are null it goes to the right of the chat box; `click_through` defaults to true (mouse clicks pass through and don't block input).

## Privacy / compliance

- No injection, no hooking, no reading game memory — only screenshots of the screen ROI, the same class of screen reading as recording software.
- However, screenshots (or OCR text) are sent to the cloud OCR / LLM **you configured**; chat may contain personal information, so use it knowingly.
- The raw OCR lines (`OCR raw lines (N): [...]`) and the raw LLM response (`LLM raw response (model): {...}`) of every call are logged at INFO to the console, including chat content; don't save terminal output if you don't want it kept. The Session itself is memory-only. `config.json` is in `.gitignore`; prefer environment variables for API keys.
- This project is not affiliated with Riot / Overwolf and is not an official tool.

## Layout

```
run.py                     CLI entry point (run / gui / pick / capture / once / say / doctor)
start_gui.bat              double-click launcher for the control panel (pythonw, no console)
loltrans/gui.py            Tkinter/ttk control panel (start/stop, pick, logs)
testdata/lol_match_chat.json  chat test set (133 messages, 6 phases / 32 categories)
tools/simulate_chat.py     random-interval replay script (SendInput Unicode into the chat box)
loltrans/inject.py         SendInput Unicode keyboard events (shared by say / simulator)
config.example.json        default config template
loltrans/config.py         defaults, env: resolution, missing-key checks
loltrans/capture.py        ROI screenshot, PNG data URL, DPI awareness
loltrans/detector.py       bottom bright-text mask + stable-frame change detector
loltrans/textnorm.py       Hangul detection, chat-line parsing, normalization and fuzzy similarity
loltrans/session.py        per-match transcript, dedupe cache, context
loltrans/ocr.py            Baidu / Tencent / Google Vision cloud OCR adapters
loltrans/llm.py            OpenAI-compatible client, prompts, JSON parsing
loltrans/pipeline.py       the two recognition pipelines + build_recognizer(cfg)
loltrans/overlay.py        Win32 layered window (UpdateLayeredWindow, per-pixel alpha, click-through)
loltrans/overlay_render.py Pillow RGBA frame rendering (independent background/text opacity, premultiplied BGRA)
loltrans/hotkeys.py        GetAsyncKeyState-polled global hotkeys (work in-game too)
loltrans/region_picker.py  drag-to-select ROI (auto-activates the LoL game window)
loltrans/app.py            threads, queues, retries, hotkey wiring
tests/                     unittest (all offline mocks)
```

## Not done yet

- Local Windows OCR mode (per the current requirements only two cloud options were built; an adapter could be added in `pipeline.py` later).
- Automatic chat-box location detection (`pick` is manual for now).
- Server-side sessions (Responses API `previous_response_id`, etc.).
- Non-Korean lines (pure English/numbers) are neither translated nor added to the Session.
- A system tray icon (the control panel can be minimized; a tray would need a dependency such as pystray).
