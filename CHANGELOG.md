# Changelog & 开发交接文档

本项目遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.0.0/) 格式，同时汇总**工程架构、环境约定与交接备忘**，供后续开发与多 Agent 协作参考。

---

## [Unreleased]

### 条漫长图检测、英文 OCR 修复与条漫连续阅读模式（2026-12）
- **Added**：
  - **条漫下拉阅读模式**（`manga_extract/studio/webtoon_view.py`、`main_window.py`、`floating_bar.py`、`shortcuts.py`）：支持通过顶栏「条漫阅读」、悬浮栏卷轴按钮或 `Ctrl+R` 切换全话连续下拉阅读；支持 `Ctrl+滚轮` 缩放宽度、`空格` 实时切换原图/叠图、「专注阅读」隐藏左右栏、滚动联动页码、以及双击任意画面跳转单页精修定位；超长图按 `2048px` 分段懒加载与释放，避免纹理上限和内存占用过高。
  - **长图自动滑窗切分检测**（`detector.py`）：针对 `height > width * 2.2` 且高度超过阈值的超长条漫自动启用重叠滑窗切片检测，优先保留未被切片边界截断的完整检测框与文本行并全局去重合并。
  - **翻译源语言自动推断**（`translation.py`、`main_window.py`）：新增 `infer_source_lang`，按批文本脚本比例自动识别英文条漫等实际语种，动态适配系统提示词及 Web 翻译参数。
- **Fixed**：
  - **英文 OCR (`TrOCRRecognizer`) 修复**（`recognizer.py`）：优先使用 `TrOCRProcessor.from_pretrained` 并以 `images=` 关键字传参（移除文本专用 `padding=True`），解决新版 `transformers` 下 `AutoProcessor` 返回 `RobertaTokenizer` 导致崩溃的问题。
  - **英文多行拼接与路由优化**（`pipeline.py`、`reading_order.py`）：修复英文多行块拼接缺空格及句末冒号被误转为省略号的问题；英文占优页面自动将同页误标为 `ja/unknown` 的横排块路由至英文识别器；条漫长图切换为自上而下的阅读排序。
- **Tests**：新增 [`tests/test_webtoon_and_eng_pipeline.py`](tests/test_webtoon_and_eng_pipeline.py)，离屏全量测试（505 项）全部通过。

---

### 项目整理与统一启动入口（2026-12）
- **Added**：新增统一工作台启动选择窗口（`scripts/run_launcher.py`）与唯一启动脚本 `run.bat`，支持启动时图形化卡片选择或快捷键 `1`/`2` 进入「漫画汉化工作台」或「小说翻译工作台」，并支持 `--manga` / `--novel` 直达参数（`manga_extract/studio/app.py` 与 `novel_studio/app.py` 抽离 `launch_with_app` 复用同一 `QApplication`）；移除冗余的 `run_studio.bat` 与 `run_novel.bat`。
- **Removed**：移除旧版 `customtkinter` 悬浮窗工具（`run_gui.bat`、`scripts/run_gui.py`、`manga_extract/gui/`、`packaging/manga_ocr_translate.spec`、`packaging/README.txt`），移除 `requirements/requirements.txt` 中的 `customtkinter` 依赖及 `packaging/build_release.ps1` 的 `-App legacy` 分支；清理前源码与本地配置已打包备份至 `backups/backup-before-cleanup-20261202.zip`。
- **Changed**：将分散的 `AGENTS.md`、`CLAUDE.md`、`.github/copilot-instructions.md` 与 `.github/prompts/` 整合归并至 `README.md` 与本文档，仓库只保留 `README.md`（对外展示）与 `CHANGELOG.md`（开发进度与交接）两份 Markdown 文档。

---

### Novel Studio（小说翻译工作台）

面向长篇小说的桌面翻译与沉浸校对工作台（`novel_extract/` + `novel_studio/`），复用 `manga_extract/translation.py` 并发翻译引擎与 `SettingsDialog`，由 `run_novel.bat` / `scripts/run_novel.py` 启动。

#### Added & Improved（第一期 + 第二期）
- **引擎层（`novel_extract/`）**：
  - `parser.py`：全量字节严格探测编码（`utf-8-sig`/`utf-8`/`gb18030`/`shift_jis`/`euc-jp`/`big5`），修复前 8KB 为纯 ASCII 导致后文乱码的问题；过滤正文场景分隔线（`─────`、`***`），避免章节被误切分。
  - `chunker.py`：滑动窗口批次切分（`batch_size` + `overlap`）；调度层记录每批负责写回的 `resp_ids`，重叠段仅作上下文辅助，避免重复计费与并发互相覆盖。
  - `glossary.py`：支持术语增删改（含 `note` 备注）与 JSON 读写；`NovelAITranslator` 利用 `self._thread_local` 按当前批次原文过滤注入术语，节省 Token 且动态适配 `target_lang`。
  - `exporter.py`：原子写入导出双语对照 / 纯译文 TXT。
- **项目数据与调度（`novel_studio/project.py` / `main_window.py`）**：
  - 项目目录格式：`novel.json` + `chapters/*.txt` + `data/*.json` + `glossary.json`。
  - `Paragraph.wants_machine_translation(overwrite=False)` 默认跳过已有译文，严格保护 `reviewed` 与 `translation_edited` 段落；支持单段重译与「重译本章（保留已校对）」。
  - 修复取消或单批失败时阅读区卡在「翻译中…」的问题；单批失败不再丢弃同批其他并发成功结果；批量返回时暂不频繁重写 `novel.json`，统一在完成/取消/切章/关窗时落盘；覆盖导入时通过 `clean_existing=True` 清理残留旧文件。
  - 欢迎页关闭窗口时不再把未布局的 `[0, 0, 0]` 覆盖写入 `splitter_sizes`。
- **阅读、校对与全窗口沉浸美学（`editor.py` / `appearance_popover.py` / `chapters_panel.py` / `glossary_panel.py`）**：
  - **顶栏与分组工具栏**：采用 `qframelesswindow.FramelessMainWindow` + 32px 紧凑 `StandardTitleBar`（置顶确保最小化/最大化/关闭按键可靠命中），使标题栏颜色随当前皮肤同步变化；工具栏全员统一为 `30px` 高的透明扁平按钮并按功能分成 4 组胶囊区（项目 / 译校 / 视图 / 外观配置），进度条置于底部状态栏。
  - **全窗口护眼纸张主题**：`AppearancePopover` 提供 6 款预设（「跟随主题」「羊皮纸」「浅绿护眼」「暖杏米白」「晴空淡蓝」「深夜护眼」），切换时标题栏、工具栏、章节栏、术语表与阅读区整窗联动变色并自动同步控件明暗（不篡改用户系统主题偏好）。
  - **排版与字体渲染**：直接将 `QFont` 写入 `QTextBrowser` 与 `QTextDocument.setDefaultFont` 并作用于 `p` 选择器，确保字体、字号（`12–32px`）、字重（`300/400/500/700`）、行距（`1.65/1.95/2.25`）与自定义文字颜色实时生效；阅读区顶部展示章节标题并支持宽屏 `760px` 居中排版。
  - **校对交互与设置**：支持「双语对照」、专注阅读（`F11`）、底部原文条快捷键（原生 `QPushButton` 避免跨主题反白）及双击段落编辑译文、整章一键校对；术语表支持备注输入与双击编辑；`SettingsDialog(..., novel_mode=True)` 隐藏漫画专属 OCR/设备卡片，且所有子弹窗统一应用 `ui_common.apply_dialog_theme` 与原生深浅色标题栏。
  - **翻译中展示**：保留原文正常显示，仅以过渡色 + 左侧 2px 蓝线指示，不再覆盖满屏「翻译中…」。
- **测试**：新增 `tests/test_novel_studio.py`（11 个用例），修复 `ChaptersPanel._ChapterDelegate` 必须继承 `qfluentwidgets.ListItemDelegate` 才不会在 `setCurrentRow` 时崩溃的隐藏缺陷。

#### TODO（待开发）
- **AI 自动提取术语候选**：翻译完成后（或点击「AI 提取」），取当前章节内容发给 AI 返回 JSON 格式的人名/地名/技能名候选列表，弹出确认框勾选后加入术语表。
- **EPUB 导入/导出**：使用 `ebooklib` 解析 epub2/3 并保留目录结构，导出时重组译文回 epub。
- **翻译记忆**：已翻段落缓存，复用相同原文译文以减少 API 计费。
- **虚拟滚动**：章节超过 500 段时按需渲染以优化大章节性能。

---

### Manga Studio（PySide6 漫画汉化工作台）

面向整话汉化的桌面工作台，复用原有引擎（`detector` / `pipeline` / `translation` / `typeset`），新增界面层与项目管理，由 `run_studio.bat` / `scripts/run_studio.py` 启动。

#### Added
- **AI API 请求计数**：每页翻译完成后在左下角进度状态显示本页实际发起的 AI API 请求数；返回条目数量异常时触发的逐条兜底请求也会计入。
- **项目文件夹**：一话一个项目（`project.json` + `pages/` + `data/`），页面、识别结果、译文、校对状态原子写入；改动约 1 秒后自动保存，切页 / 切项目 / 关窗时立即保存。
- **三栏工作区**（浅色 / 深色 / 跟随系统，强调色取系统主题色）：页面缩略图列表（状态点、拖动排序、右键重新识别 / 删除）、画布、校对栏。
- **画布**：`Ctrl+滚轮` 缩放、拖动平移、双击适应窗口、点击选中文本块；文本块框带编号徽标；底部悬浮栏支持翻译菜单、**叠图 ⇄ 原图**切换（`空格`）、文本框开关、缩放按钮；叠图后台渲染并防抖，丢弃过期结果。
- **识别队列**：单线程串行识别，页面显示「排队中 / 识别中 / 已识别」；模型在后台线程加载，窗口先出现；重新识别已有译文/手改页面前会弹确认。
- **校对栏与一键校对**：每个文本块一张卡片（序号、方向、已校对勾选、单块重译、可编辑原文和译文），与画布**双向定位**；支持 `Ctrl+Shift+Return` 一键校对整页有文字块（再按取消）。
- **机翻保护**：`reviewed` 或 `translation_edited` 块跳过机翻（单块刷新除外，仍跳过已校对）；异步结果写回前二次校验原文与条件。
- **三种导入方式**：剪贴板（`Ctrl+V`）、多屏物理像素截图（`Ctrl+Shift+S`）、网页静态图片解析抓取（支持 `data-src`、`srcset`、`<picture>`、`<noscript>`、`<base href>` 与自定义 Referer）。
- **设置与公共主题组件**：普通翻译 / AI 翻译 / 译文排版 / OCR 语言 / 性能配置，支持 `novel_mode=True` 精简模式；`ui_common.py` 提供 `apply_titlebar_theme` 与 `apply_dialog_theme` 统一各弹窗风格。
- **导出、快捷键与打包**：整话图片 / 当前页 / 文本 / JSON 后台导出；快捷键统一在 `shortcuts.py` 维护；`--selftest` 冒烟检查与 `packaging/build_release.ps1` 打包脚本；多尺寸图标 `assets/app.ico`。

#### 引擎与排版近期升级
- **极速并发 AI 翻译**：`TranslationWorker` 接入 `ThreadPoolExecutor` 多页并发（Web 免费通道维持单线程限流）；支持 `response_format: {"type": "json_object"}` 与 `reasoning_effort: "none"`（不支持时自动降级重试）；取消 AI 页间休眠；`clean_ocr_text` 自动修复竖排省略号误识别为冒号与句首逗号噪点。
- **竖排排版与字体字号**：`…` `—` `～` 旋转 90° 居中，标点避头，1–2 位数字/字母横排一格；设置中支持系统 CJK 字体扫描、倍率缩放与单块固定字号覆盖。
- **检测框可编辑与区域重检**：8 手柄拖拽缩放、右键新增/删除/单框重检（`conf≈0.2` 宽松阈值，保留已有译文与校对状态）。
- **多语言 OCR（韩文 + 英文）**：新增 `TrOCRRecognizer`，支持日/韩主语言与英文混合路由识别，`source_lang` 同步联动翻译通道。

#### Changed & Fixed
- `data/*.json` 扩展 `source`、`translation`、`reviewed`、`source_edited`、`translation_edited` 字段并向后兼容旧格式。
- `EngineWorker.reload()`、`pipeline.extract_page(on_progress=…)`、`recognizer.recognize_many(on_progress=…)` 供 Studio 接入进度。
- `scripts/run_studio.py` 与 `novel_studio/app.py` 退出时使用 `os._exit` 规避 torch / onnxruntime / Qt 析构冲突崩溃。
- 修正 `packaging/build_release.ps1` 中 `System32\tar.exe` 的路径制表符问题；补齐 `tests/` 离屏回归测试。

---

## [0.4.0] — 之前版本

> 详情见 Git 提交记录：新增 GPU 加速支持（DirectML / CUDA / OpenVINO）、批量导出叠图、手动校对窗口、多套 AI API 预设管理、关闭思考模式选项等。

---

## 开发架构与交接规范（Dev Handoff）

> 本节整合自原 `AGENTS.md` / `CLAUDE.md` / `.github/` 规范，为后续开发与 AI Agent 协作的唯一工程参考。

### 1. 目录与分层
- **漫画引擎层（不依赖界面，尽量保持纯逻辑）**：`manga_extract/detector.py`、`pipeline.py`、`recognizer.py`、`translation.py`、`typeset.py`、`runtime.py`、`image_io.py`、`reading_order.py`、`visualize.py`。
- **Manga Studio 界面层（`manga_extract/studio/`）**：
  - `project.py`：项目读写与数据模型（`BlockData` / `PageData` / `Project`），纯 Python 可单测。
  - `main_window.py`：三栏主窗口、状态流转与信号中枢；`pages_panel.py` / `canvas.py` / `blocks_panel.py` / `floating_bar.py` / `overlay.py`。
  - `workers.py`：`EngineWorker` 与并发 `TranslationWorker`，通过 Qt 信号回传主线程。
  - `web_import.py` / `web_worker.py` / `web_dialog.py`（仅用标准库静态解析 + Referer）、`capture_qt.py`、`export.py` / `export_dialog.py`、`settings_dialog.py`、`shortcuts.py`（快捷键唯一来源）、`ui_common.py`。
- **小说引擎与工作台**：`novel_extract/`（`parser.py`、`chunker.py`、`glossary.py`、`exporter.py`）与 `novel_studio/`（`app.py`、`main_window.py`、`chapters_panel.py`、`editor.py`、`glossary_panel.py`、`appearance_popover.py`、`project.py`、`workers.py`、`config.py`）。
- **项目文件夹格式**：
  - 漫画：`project.json` + `pages/` + `data/*.json`
  - 小说：`novel.json` + `chapters/*.txt` + `data/*.json` + `glossary.json`
- **程序图标**：`assets/app.ico`（Studio 通过 `config.APP_ICON_PATH` 加载，PyInstaller `spec` 的 `datas` 需随包分发）。

### 2. 环境、运行与测试命令
- 使用仓库内 `.venv`，安装分两步：
  1. `pip install -r requirements\requirements.txt` 与 `pip install -r requirements\requirements-studio.txt`
  2. `pip install --no-deps PySide6-Fluent-Widgets PySideSix-Frameless-Window`（**不要去掉 `--no-deps`**，否则会拉取完整 PySide6 含 QtWebEngine）
- 启动：`run.bat`（弹出工作台选择窗，或传 `--manga` / `--novel`），以及 `python scripts\run_launcher.py` / `python scripts\run_studio.py` / `python scripts\run_novel.py`。
- 离屏全量测试（不加载真实模型与显示器）：
  ```powershell
  $env:QT_QPA_PLATFORM = "offscreen"
  .\.venv\Scripts\python.exe -m unittest discover -s tests
  ```
- 冒烟检查：`MangaStudio.exe --selftest result.txt`（结果以 `OK` 开头为通过）。
- 打包：`powershell -ExecutionPolicy Bypass -File packaging\build_release.ps1`（含自检与压缩）。
- 本机访问 GitHub 需代理 `127.0.0.1:7890`。

### 3. 必须遵守的工程约定
1. **导入顺序**：先导入 `PySide6`，再导入 `torch` / `onnxruntime` / `cv2`，反过来会导致 DLL 加载失败；漫画识别引擎在窗口显示后的后台线程加载。
2. **Anaconda 环境**：conda 的 `icuuc.dll` 会覆盖系统版本，`manga_extract/studio/bootstrap.py` 的 `prepare_windows_dlls()` 会在 PySide6 导入前预加载系统 DLL，**严禁删除**。
3. **退出机制**：`run()` 在数据保存完毕后使用 `os._exit`，防止 `torch` / `onnxruntime` / `Qt` 退出析构冲突崩溃。
4. **人工成果保护**：`reviewed` 或 `translation_edited` 的段落/文本块必须跳过机翻；异步结果回来时需二次校验状态。
5. **原子落盘**：JSON 一律先写 `.tmp` 再 `os.replace`；编辑防抖约 800 ms，切页/切章/切项目/关窗时立即保存。
6. **线程与信号**：禁止在非主线程操作 Qt 控件，跨线程一律通过信号连接到 QObject 绑定方法；叠图重绘防抖约 300 ms 并丢弃过期结果。
7. **UI 一致性**：所有回答与代码注释用中文，标识符用英文；主题配色统一在深/浅色与纸张模式下保持可读；新建弹窗应调用 `ui_common.apply_dialog_theme` 同步原生标题栏与背景。
8. **配置与 Git 安全**：不修改/删除用户真实 `studio_config.json` / `novel_config.json` / `translate_config.json` / `engine_config.json`（均在 `.gitignore`），测试中禁止写入真实配置路径；未明确要求时不提交/推送；删除文件或重置操作前先确认或备份。

### 4. 测试约定与已知限制
- **测试替身**：漫画 Studio 测试通过构造参数注入假引擎、假翻译器、假网站和假对话框（见 `tests/_studio_fakes.py`）；小说工作台测试在 `tests/test_novel_studio.py`。
- **Qt 测试注意**：中文输入测试用 IME 辅助函数 `type_text`，不要用 `QTest.keyClicks`；测试结束务必调用 `dispose_window(app, win)` / `dispose_widget(app, widget)` 释放资源。
- **已知人工未验证项**：真实 IME 打字、AI 真实 API 通道（需 Key）、多显示器截图、真实模态对话框交互；`PySide6-Fluent-Widgets` (GPLv3) / `PySideSix-Frameless-Window` (LGPLv3) / `comic-text-detector` (GPL-3.0) 对外分发前需遵守对应开源协议。
