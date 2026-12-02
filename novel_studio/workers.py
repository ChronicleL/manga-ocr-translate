"""小说翻译工作线程：复用 TranslationWorker，提供小说专用的 AI 翻译器子类。"""

from __future__ import annotations

from typing import List, Sequence

from manga_extract.studio.workers import TranslationWorker   # noqa: F401
from manga_extract.translation import AIConfig, AITranslator
from novel_extract.glossary import Glossary

_TARGET_NAMES = {
    "zh-CN": "简体中文",
    "zh-TW": "繁體中文",
    "en": "English",
}


class NovelAITranslator(AITranslator):
    """AITranslator 的小说子类：覆盖 system_prompt，注入按批过滤的术语表和小说上下文规则。"""

    def __init__(self, config: AIConfig, glossary: Glossary,
                 target_lang: str = "zh-CN", source_lang: str = "ja") -> None:
        super().__init__(config=config, target_lang=target_lang, source_lang=source_lang)
        self._glossary = glossary

    def translate(self, texts: Sequence[str]) -> List[str]:
        items = list(texts)
        self._thread_local.current_texts = items
        try:
            return super().translate(items)
        finally:
            self._thread_local.current_texts = None

    def system_prompt(self) -> str:
        src_name = self._LANG_NAMES.get(self.source_lang, self.source_lang)
        tgt_name = _TARGET_NAMES.get(self.target_lang, self.target_lang)
        current_texts = getattr(self._thread_local, "current_texts", None)
        glossary_fragment = self._glossary.to_prompt_fragment(current_texts)

        head = f"你是资深的{src_name}小说翻译与本地化专家。\n\n"
        if glossary_fragment:
            head += glossary_fragment + "\n\n"
        head += (
            "【上下文规则】\n"
            "用户输入的是同一章节中按阅读顺序排列的段落 JSON 数组。\n"
            "1. 通读所有段落，保持说话人、代词和语气的前后一致；\n"
            "2. 保持条目数量与顺序完全不变，不合并也不拆分。\n\n"
            "【风格要求（优先遵守）】\n"
        )
        tail = (
            "\n\n【输出格式】\n"
            f"把每一条{src_name}按上面的要求翻译成{tgt_name}，"
            "保持条目数量与顺序不变，不加解释。"
            "只输出一个标准的 JSON 字符串数组，每个元素对应一条译文。"
        )
        style = (self.config.prompt or "").strip() or self.DEFAULT_STYLE
        return f"{head}{style}{tail}"


def build_novel_translator(translation_config, glossary: Glossary,
                            source_lang: str = "ja") -> object:
    """根据翻译配置构建翻译器（AI 时使用 NovelAITranslator）。"""
    if translation_config.mode == "ai" and translation_config.ai:
        return NovelAITranslator(
            config=translation_config.ai,
            glossary=glossary,
            target_lang=translation_config.target_lang,
            source_lang=source_lang,
        )
    # 网页翻译：通过 TranslationConfig 自带的 build_translator() 方法构建
    return translation_config.build_translator()
