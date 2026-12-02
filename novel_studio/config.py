"""小说工作台的本机配置（主题、最近项目、窗口状态等）。"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List

MAX_RECENT = 8
THEMES = ("auto", "light", "dark")
FONT_WEIGHTS = (300, 400, 500, 700)
LINE_HEIGHTS = (1.65, 1.95, 2.25)

# 阅读器全窗口护眼背景预设表：不仅改阅读区，同步提供窗口底色、侧栏卡片色与边框
READER_BG_PRESETS = {
    "theme": {
        "label": "跟随主题",
        "swatch": "",
    },
    "parchment": {
        "label": "羊皮纸",
        "swatch": "#f4ecd8",
        "win_bg": "#e8dec4",
        "card_bg": "#efe6cf",
        "bg": "#f4ecd8",
        "fg": "#3f301e",
        "src_fg": "#7a6750",
        "pending_fg": "#614e39",
        "bar_bg": "#eae0c6",
        "border": "rgba(63,48,30,0.11)",
        "is_dark": False,
    },
    "green": {
        "label": "浅绿护眼",
        "swatch": "#d7ebd9",
        "win_bg": "#c3dec6",
        "card_bg": "#cde5d0",
        "bg": "#d7ebd9",
        "fg": "#1c3320",
        "src_fg": "#4b6951",
        "pending_fg": "#38543d",
        "bar_bg": "#c9e2cc",
        "border": "rgba(28,51,32,0.11)",
        "is_dark": False,
    },
    "warm": {
        "label": "暖杏米白",
        "swatch": "#faf6ee",
        "win_bg": "#ece5d8",
        "card_bg": "#f4efe6",
        "bg": "#faf6ee",
        "fg": "#332b22",
        "src_fg": "#786e62",
        "pending_fg": "#595045",
        "bar_bg": "#efe8da",
        "border": "rgba(51,43,34,0.10)",
        "is_dark": False,
    },
    "slate": {
        "label": "晴空淡蓝",
        "swatch": "#e8eff6",
        "win_bg": "#d4dfe9",
        "card_bg": "#dde7f0",
        "bg": "#e8eff6",
        "fg": "#1e293b",
        "src_fg": "#55657b",
        "pending_fg": "#425166",
        "bar_bg": "#dae4ee",
        "border": "rgba(30,41,59,0.10)",
        "is_dark": False,
    },
    "night": {
        "label": "深夜护眼",
        "swatch": "#181a20",
        "win_bg": "#0e0f12",
        "card_bg": "#14151a",
        "bg": "#181a20",
        "fg": "#c8cdd6",
        "src_fg": "#7a8294",
        "pending_fg": "#949cab",
        "bar_bg": "#121318",
        "border": "rgba(255,255,255,0.08)",
        "is_dark": True,
    },
}


def _settings_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def _resource_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return Path(__file__).resolve().parents[1]


NOVEL_CONFIG_PATH = _settings_root() / "novel_config.json"
APP_ICON_PATH = _resource_root() / "assets" / "app.ico"


@dataclass
class NovelConfig:
    theme: str = "auto"
    recent_projects: List[str] = field(default_factory=list)
    window_geometry: str = ""
    # QSplitter 左/中两栏的像素宽度；右栏单独管理
    splitter_sizes: List[int] = field(default_factory=list)
    right_panel_visible: bool = False   # 右栏默认折叠
    right_panel_width: int = 260        # 展开时的右栏宽度
    batch_size: int = 30                # 每批翻译的段落数
    overlap: int = 5                    # 相邻批次重叠段落数
    last_export_folder: str = ""
    reader_font_path: str = ""          # 空 = 系统 CJK 字体
    reader_font_size: int = 17          # 阅读区字号（px）
    reader_font_weight: int = 400       # 字体粗细（300/400/500/700）
    reader_line_height: float = 1.95    # 行高倍率（1.65/1.95/2.25）
    reader_bg_preset: str = "theme"     # 阅读背景预设（theme/parchment/green/warm/slate/night）
    reader_text_color: str = ""         # 自定义文字颜色（#rrggbb，空 = 跟随背景预设推荐色）

    # --- 最近项目 ---
    def remember_project(self, folder: str | Path) -> None:
        folder = str(Path(folder))
        self.recent_projects = [folder] + [p for p in self.recent_projects if p != folder]
        del self.recent_projects[MAX_RECENT:]

    def forget_project(self, folder: str | Path) -> None:
        self.recent_projects = [p for p in self.recent_projects if p != str(Path(folder))]

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object) -> "NovelConfig":
        cfg = cls()
        if not isinstance(data, dict):
            return cfg
        if data.get("theme") in THEMES:
            cfg.theme = data["theme"]
        recent = data.get("recent_projects")
        if isinstance(recent, list):
            cfg.recent_projects = [str(p) for p in recent if isinstance(p, str)][:MAX_RECENT]
        for name in ("window_geometry", "last_export_folder"):
            if isinstance(data.get(name), str):
                setattr(cfg, name, data[name])
        sizes = data.get("splitter_sizes")
        if isinstance(sizes, list) and all(isinstance(s, int) and s >= 0 for s in sizes):
            cfg.splitter_sizes = sizes
        for name in ("right_panel_visible",):
            if isinstance(data.get(name), bool):
                setattr(cfg, name, data[name])
        for name in ("right_panel_width", "batch_size", "overlap", "reader_font_size"):
            v = data.get(name)
            if isinstance(v, int) and v > 0:
                setattr(cfg, name, v)
        if isinstance(data.get("reader_font_path"), str):
            cfg.reader_font_path = data["reader_font_path"]
        fw = data.get("reader_font_weight")
        if isinstance(fw, int) and fw in FONT_WEIGHTS:
            cfg.reader_font_weight = fw
        lh = data.get("reader_line_height")
        if isinstance(lh, (int, float)) and float(lh) in LINE_HEIGHTS:
            cfg.reader_line_height = float(lh)
        bg = data.get("reader_bg_preset")
        if isinstance(bg, str) and bg in READER_BG_PRESETS:
            cfg.reader_bg_preset = bg
        tc = data.get("reader_text_color")
        if isinstance(tc, str):
            cfg.reader_text_color = tc.strip()
        return cfg

    def save(self, path: str | Path = NOVEL_CONFIG_PATH) -> None:
        path = Path(path)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    @classmethod
    def load(cls, path: str | Path = NOVEL_CONFIG_PATH) -> "NovelConfig":
        path = Path(path)
        if not path.is_file():
            return cls()
        try:
            return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            return cls()
