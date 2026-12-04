# Manga & Novel Studio (漫画汉化与小说翻译工作台)

<div align="center">

![Python Version](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)
![PySide6](https://img.shields.io/badge/GUI-PySide6%20Fluent-41CD52?logo=qt&logoColor=white)
![OCR](https://img.shields.io/badge/OCR-manga--ocr%20%7C%20TrOCR-orange)
![Acceleration](https://img.shields.io/badge/Inference-DirectML%20%7C%20CUDA%20%7C%20CPU-blue)
![License](https://img.shields.io/badge/License-GPL--3.0-green)

**一个现代、高效、全流程的漫画 OCR 汉化排版与长篇小说 AI 翻译工作台**  
*Manga Studio（漫画检测 · OCR · 并发翻译 · 竖排嵌字） · Novel Studio（智能分章 · 术语表注入 · 沉浸护眼阅读）*

[特性亮点](#-特性亮点) • [工作台预览](#-工作台预览) • [快速开始](#-快速开始) • [快捷键速查](#-快捷键速查) • [命令行-cli-使用](#-命令行-cli-使用) • [目录结构](#-目录结构)

</div>

---

## ✨ 特性亮点

### 🎨 Manga Studio（漫画汉化工作台）
- 🚀 **智能检测与漫画阅读顺序解析**
  - **精准定位与长图切片**：基于 `comic-text-detector` ONNX 模型，纯 CPU 或 DirectML / CUDA 毫秒级检测；对超长条漫自动启用重叠滑窗切片检测并去重，大幅提升长图召回率。
  - **日漫 / 条漫双排版重构**：常规页按**从右向左、从上向下**排列；长图条漫自动切换为**自上而下**阅读序；竖排与横排混排自动识别。
  - **画布与条漫双视图**：支持单页 8 手柄精修画布与 **条漫连续下拉阅读模式（`Ctrl+R`）**（懒加载分段切片、专注阅读隐藏侧栏、双击快速定位精修）。
- 🔤 **多语言文字识别与标点修复**
  - **主语言**：集成日漫专用 [`manga-ocr`](https://github.com/kha-white/manga-ocr) VisionEncoderDecoder 模型。
  - **多语言路由**：基于 `TrOCR` 扩展支持**韩文**与**英文**（如 `microsoft/trocr-base-printed`），自动按语种路由分流。
  - **OCR 噪点清洗**：内置智能标点修正规则，自动将气泡首尾误识别为冒号的省略号（如 `：ごめん`）还原为 `…ごめん`，清除外切线噪点。
- 🎨 **智能排版与译文叠图 (Typeset)**
  - **竖排符号矫正**：自动识别 `…`、`—`、`～` 等横向符号并 90° 旋转居中，标点避头避尾，1~2 位数字横排一格。
  - **实时对比与多元导入**：空格键在**原图 ⇄ 叠图**之间瞬时切换；支持本地图片/文件夹、剪贴板（`Ctrl+V`）、多屏物理像素截图及网页漫画章节图片一键抓取。

### 📖 Novel Studio（小说翻译工作台）
- 📚 **智能文本解析与工程化管理**
  - **自动编码与分章**：全量字节严格探测 UTF-8 / GB18030 / Shift-JIS / EUC-JP / Big5 编码，自动识别中/日/英常见章节标题（过滤正文场景分隔线），以 `novel.json` + `chapters/` + `data/` + `glossary.json` 原子落盘。
- 🧠 **术语表精准注入与上下文连贯翻译**
  - **按批匹配术语表**：支持添加/双击编辑术语（原文、译文、备注），并发翻译时仅筛选当前批次出现过的术语注入 System Prompt，节省 Token 并提升一致性。
  - **滑动窗口上下文**：带重叠段落的批次切分仅将上下文用于辅助理解，不重复计费也不互相覆盖，共享全功能 AI（OpenAI / DeepSeek 协议）并发与免费网页翻译通道。
- 🌿 **全窗口沉浸式护眼阅读与校对**
  - **护眼纸张皮肤**：内置「羊皮纸」「浅绿护眼」「暖杏米白」「晴空淡蓝」「深夜护眼」「跟随主题」6 套皮肤，标题栏、工具栏、章节栏与阅读区整窗联动变色。
  - **细腻排版定制**：支持自由切换系统 CJK 字体、字号（`12–32px`）、字重（细体/标准/适中/加粗）、段落行距（`1.65 / 1.95 / 2.25`）与文字颜色，宽屏自动居中排版。
  - **双语校对闭环**：支持「双语对照」与「专注阅读（`F11`）」切换，双击段落或底部操作栏直接编辑译文、单段重译与整章/逐段标记校对（受保护段落不会被机翻覆盖），一键导出双语对照或纯译文 TXT。

---

## 🖥️ 工作台预览

<div align="center">
<img width="1000" alt="Manga Studio Interface" src="https://github.com/user-attachments/assets/50a20fb7-1313-40e7-a47d-936395ecacd0" />
</div>

* **三栏现代工作区**：左侧页面/章节状态列表 + 中间交互式画布/沉浸阅读视图 + 右侧逐块校对/术语表管理栏。*

---

## 📦 快速开始

### 1. 环境准备与依赖安装

需要 Python 3.10+（已在 Python 3.10 ~ 3.13 验证）：

```powershell
# 1. 创建虚拟环境并激活
python -m venv .venv
.\.venv\Scripts\activate

# 2. 安装基础运行依赖
pip install -r requirements\requirements.txt

# 3. 安装工作台界面依赖（注意保持 --no-deps 避免拉取臃肿组件）
pip install -r requirements\requirements-studio.txt
pip install --no-deps PySide6-Fluent-Widgets PySideSix-Frameless-Window
```

> **可选硬件加速（大幅提升漫画检测速度）**：  
> 安装 `pip install onnxruntime-directml`（AMD / NVIDIA / Intel 显卡通用，免配 CUDA，单页检测 18s ➔ 0.1s）。

### 2. 下载漫画文本检测模型

```powershell
python scripts\download_models.py
```
*检测模型（约 95 MB）将保存至 `models/comic-text-detector.onnx`（仅使用小说工作台时可跳过此步）。*

### 3. 启动工作台

```powershell
# 统一启动入口：双击 run.bat 弹出模式选择窗口，按 1 / 2 或点击卡片进入对应工作台
.\run.bat
# 或命令行运行：
python scripts\run_launcher.py

# 也可附带参数直接启动指定工作台：
.\run.bat --manga    # 直接进入漫画汉化工作台
.\run.bat --novel    # 直接进入小说翻译工作台
```

---

## ⌨️ 快捷键速查

### Manga Studio（漫画工作台）
| 快捷键 | 功能说明 | 快捷键 | 功能说明 |
| :--- | :--- | :--- | :--- |
| `Ctrl+N` / `Ctrl+O` | 新建 / 打开项目 | `Ctrl+T` / `Ctrl+Shift+T` | 翻译当前页 / 全部页面 |
| `Ctrl+I` | 导入图片或目录 | `Ctrl+E` | 导出整话图片 |
| `Ctrl+V` | 粘贴剪贴板图片 | `Ctrl+,` | 打开设置中心 |
| `Ctrl+Shift+S` | 多屏屏幕区域截图 | `F5` | 重新识别当前页 |
| `Alt+←` / `Alt+→` | 切换上一页 / 下一页 | `Alt+↑` / `Alt+↓` | 切换文本块（光标定位至译文框） |
| `空格` (Space) | **原图 ⇄ 叠图** 瞬时切换 | `Ctrl+Enter` | 标记当前块已校对并跳转下一块 |
| `Ctrl+B` | 开启 / 隐藏文本检测框 | `Ctrl+Shift+Return` | **一键校对整页**（再次按下取消） |
| `Ctrl+R` | 切换 **单页精修 ⇄ 条漫下拉阅读** | | |

### Novel Studio（小说工作台）
| 快捷键 | 功能说明 | 快捷键 | 功能说明 |
| :--- | :--- | :--- | :--- |
| `Alt+←` / `Alt+→` | 切换上一章 / 下一章 | `Ctrl+T` / `Ctrl+Shift+T` | 翻译本章 / 翻译全书 |
| `Ctrl+=` / `Ctrl+-` | 放大 / 缩小阅读字号 | `F11` | 开启 / 退出专注阅读模式 |

---

## 🖥️ 命令行 (CLI) 使用

支持无图形界面漫画批处理与打包冒烟自检：

```powershell
# 1. 识别单张或多张漫画图片，输出 TXT
python -m manga_extract samples\1.png samples\2.png

# 2. 批量处理整个目录，输出带有坐标的 JSON 与标注调试图 (*.vis.png)
python -m manga_extract samples\ --json --vis -o out

# 3. 指定硬件推理后端与批处理并发
python -m manga_extract samples\ --device auto --ocr-batch 8 -o out

# 4. 打包发布与自动化自检冒烟测试
powershell -ExecutionPolicy Bypass -File packaging\build_release.ps1
```

---

## 🏗️ 目录结构

```text
manga-ocr-translate/
├── manga_extract/             # 漫画处理核心引擎与工作台
│   ├── detector.py            # YOLOv5 + DBNet 文本块与文本行检测器
│   ├── reading_order.py       # 漫画阅读顺序算法与文本行分组
│   ├── recognizer.py          # manga-ocr 与 TrOCR 多语言文字识别封装
│   ├── translation.py         # AI (OpenAI/DeepSeek) 与 Web 多线程翻译引擎
│   ├── typeset.py             # 竖排排版、标点矫正、文字擦除与渲染叠图
│   ├── pipeline.py            # 端到端检测-排序-OCR 处理管道与文本清洗
│   └── studio/                # Manga Studio 桌面工作台 (PySide6)
├── novel_extract/             # 小说解析、分块、术语表与导出核心层
├── novel_studio/              # Novel Studio 小说阅读校对工作台 (PySide6)
├── scripts/                   # 启动与模型下载脚本 (run_launcher.py / run_studio.py / run_novel.py)
├── packaging/                 # PyInstaller 打包配置与发布脚本
├── requirements/              # 分层依赖清单 (requirements.txt / -studio.txt / -build.txt)
├── tests/                     # 自动化离屏回归单元测试集
└── run.bat                    # 统一图形界面启动器（选择漫画或小说工作台）
```

---

## 🧪 自动化测试

项目拥有完善的自动化离屏单元测试，无需显示器与真实模型权重即可验证逻辑：

```powershell
$env:QT_QPA_PLATFORM="offscreen"
python -m unittest discover -s tests
```

---

## 📄 开源许可与声明

- 本项目界面基于 [PySide6](https://www.qt.io/)、[PySide6-Fluent-Widgets](https://github.com/zhiyiYo/PySide-Fluent-Widgets) (GPLv3) 与 [PySideSix-Frameless-Window](https://github.com/zhiyiYo/PyQt-Frameless-Window) (LGPLv3) 构建。
- 文字检测模型源自 [comic-text-detector](https://github.com/dmMaze/comic-text-detector) (GPL-3.0)。
- 日文文字识别基于 [manga-ocr](https://github.com/kha-white/manga-ocr) (Apache-2.0)。
- 仅供个人汉化交流、无障碍阅读与学术研究使用。
