"""Japanese -> Chinese translation backends.

Two kinds of backend are supported, selected by :class:`TranslationConfig.mode`:

* ``"web"`` -- free online translators (Google, 有道, MyMemory), no API key.
* ``"ai"``  -- any OpenAI-compatible chat-completions endpoint.

All backends return one translated string per input string, preserving order,
so the caller can render "原文一句 / 译文一句".
"""

from __future__ import annotations

import json
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)

# UI label -> language code used by the web engines.
TARGET_LANGUAGES: Dict[str, str] = {
    "简体中文": "zh-CN",
    "繁體中文": "zh-TW",
    "English": "en",
}

WEB_ENGINES: Dict[str, str] = {
    "谷歌": "google",
    "有道": "youdao",
    "MyMemory": "mymemory",
}


class TranslationError(RuntimeError):
    """Raised when a translation backend fails."""


# --------------------------------------------------------------------------- #
# HTTP helpers
# --------------------------------------------------------------------------- #
def _http_get_json(url: str, timeout: float = 20.0) -> object:
    return json.loads(_http_get(url, timeout))


def _http_get(url: str, timeout: float = 20.0) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return _read(request, timeout)


def _http_post_json(url: str, payload: dict, headers: Optional[dict], timeout: float) -> object:
    body = json.dumps(payload).encode("utf-8")
    merged = {"User-Agent": USER_AGENT, "Content-Type": "application/json"}
    merged.update(headers or {})
    request = urllib.request.Request(url, data=body, headers=merged, method="POST")
    return json.loads(_read(request, timeout))


# Friendly hints for the status codes the free web engines commonly return.
_HTTP_HINTS: Dict[int, str] = {
    400: "请求被拒绝",
    401: "需要身份验证",
    403: "访问被拒绝",
    404: "接口不存在",
    408: "请求超时",
    429: "请求过于频繁，稍后再试或换个引擎",
    500: "服务器内部错误",
    502: "网关错误",
    503: "服务暂时不可用",
    504: "网关超时",
}


def _plain_snippet(body: str, limit: int = 160) -> str:
    """Reduce an error body to a short single-line hint.

    Error pages are usually full HTML documents (e.g. Google's 429), which are
    meaningless to the user, so they are dropped entirely.
    """
    text = body.strip()
    if not text or re.search(r"<\s*(?:!doctype|html|head|body|meta|title)\b", text, re.I):
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit].rstrip() + "…" if len(text) > limit else text


def _http_error(code: int, body: str) -> TranslationError:
    label = f"HTTP {code}"
    if code in _HTTP_HINTS:
        label += f"（{_HTTP_HINTS[code]}）"
    snippet = _plain_snippet(body)
    return TranslationError(f"{label}：{snippet}" if snippet else label)


def _read(request: urllib.request.Request, timeout: float) -> str:
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        raise _http_error(exc.code, body) from exc
    except urllib.error.URLError as exc:
        raise TranslationError(f"网络错误：{exc.reason}") from exc
    except TimeoutError as exc:
        raise TranslationError("请求超时") from exc


def _chunked(items: Sequence[str], max_items: int, max_chars: int) -> List[List[str]]:
    chunks: List[List[str]] = []
    current: List[str] = []
    size = 0
    for item in items:
        if current and (len(current) >= max_items or size + len(item) > max_chars):
            chunks.append(current)
            current, size = [], 0
        current.append(item)
        size += len(item)
    if current:
        chunks.append(current)
    return chunks


# --------------------------------------------------------------------------- #
# Backends
# --------------------------------------------------------------------------- #
import time as _time   # noqa: E402 – placed here to keep the module header clean


class BaseTranslator:
    """Translate a list of strings, preserving order."""

    name = "base"
    # Seconds to sleep between consecutive PAGE-level jobs (enforced by the worker thread).
    inter_page_delay: float = 2.0
    # Seconds to sleep between consecutive HTTP requests *within* a single page.
    # Set by each subclass according to how strict its endpoint is.
    inter_chunk_delay: float = 0.0

    def __init__(self, target_lang: str = "zh-CN", timeout: float = 25.0) -> None:
        self.target_lang = target_lang
        self.timeout = timeout

    def translate(self, texts: Sequence[str]) -> List[str]:
        results = []
        items = list(texts)
        for i, text in enumerate(items):
            results.append(self._translate_one(text))
            if i < len(items) - 1:
                self._chunk_sleep()
        return results

    def _translate_one(self, text: str) -> str:
        raise NotImplementedError

    def _chunk_sleep(self) -> None:
        """Call after each HTTP request inside a multi-chunk translate() loop."""
        if self.inter_chunk_delay > 0:
            _time.sleep(self.inter_chunk_delay)


class GoogleTranslator(BaseTranslator):
    """Free Google endpoint (``dict-chrome-ex`` client).

    Multiple ``q`` parameters are answered with one translation per item, which
    keeps the output aligned with the input.
    """

    name = "google"
    URL = "https://clients5.google.com/translate_a/t"
    inter_page_delay: float = 1.5
    inter_chunk_delay: float = 0.5

    def __init__(self, target_lang: str = "zh-CN", source_lang: str = "ja",
                 timeout: float = 25.0) -> None:
        super().__init__(target_lang=target_lang, timeout=timeout)
        self.source_lang = source_lang

    def translate(self, texts: Sequence[str]) -> List[str]:
        results: List[str] = []
        chunks = list(_chunked(list(texts), max_items=6, max_chars=700))
        for i, chunk in enumerate(chunks):
            params: List[Tuple[str, str]] = [
                ("client", "dict-chrome-ex"),
                ("sl", self.source_lang),
                ("tl", self.target_lang),
            ]
            params += [("q", text) for text in chunk]
            data = _http_get_json(f"{self.URL}?{urllib.parse.urlencode(params)}", self.timeout)
            values = self._as_list(data)
            if len(values) != len(chunk):
                # Fall back to one request per item if the batch misbehaves.
                values = [self._translate_one(text) for text in chunk]
            results.extend(values)
            if i < len(chunks) - 1:
                self._chunk_sleep()
        return results

    def _translate_one(self, text: str) -> str:
        params = urllib.parse.urlencode(
            {"client": "dict-chrome-ex", "sl": self.source_lang, "tl": self.target_lang, "q": text}
        )
        return self._as_list(_http_get_json(f"{self.URL}?{params}", self.timeout))[0]

    @staticmethod
    def _as_list(data: object) -> List[str]:
        if isinstance(data, str):
            return [data]
        if isinstance(data, list):
            # Sometimes returns [["t1"], ["t2"]]; flatten one level of lists.
            flat: List[str] = []
            for item in data:
                if isinstance(item, list):
                    flat.append("".join(str(part) for part in item))
                else:
                    flat.append(str(item))
            return flat
        raise TranslationError(f"谷歌返回了意外的数据：{str(data)[:200]}")


class YoudaoTranslator(BaseTranslator):
    """Free 有道 demo endpoint; newline-joined input comes back line-aligned.

    有道免费 Demo 限速极严（errorCode 411），需要较长的页间和块间延迟。
    """

    name = "youdao"
    URL = "https://aidemo.youdao.com/trans"
    _TO = {"zh-CN": "zh-CHS", "zh-TW": "zh-CHT", "en": "en"}
    inter_page_delay: float = 5.0    # 页间至少 5 秒，否则容易触发 411
    inter_chunk_delay: float = 3.0   # 块间至少 3 秒

    def __init__(self, target_lang: str = "zh-CN", source_lang: str = "ja",
                 timeout: float = 25.0) -> None:
        super().__init__(target_lang=target_lang, timeout=timeout)
        self.source_lang = source_lang

    def translate(self, texts: Sequence[str]) -> List[str]:
        results: List[str] = []
        chunks = list(_chunked(list(texts), max_items=10, max_chars=900))
        for i, chunk in enumerate(chunks):
            params = urllib.parse.urlencode(
                {"q": "\n".join(chunk), "from": self.source_lang,
                 "to": self._TO.get(self.target_lang, "zh-CHS")}
            )
            data = _http_get_json(f"{self.URL}?{params}", self.timeout)
            if not isinstance(data, dict) or str(data.get("errorCode")) != "0":
                raise TranslationError(f"有道返回错误：{str(data)[:200]}")
            parts = "\n".join(data.get("translation") or []).split("\n")
            if len(parts) != len(chunk):
                parts = [self._translate_one(text) for text in chunk]
            results.extend(parts)
            if i < len(chunks) - 1:
                self._chunk_sleep()
        return results

    def _translate_one(self, text: str) -> str:
        params = urllib.parse.urlencode(
            {"q": text, "from": self.source_lang, "to": self._TO.get(self.target_lang, "zh-CHS")}
        )
        data = _http_get_json(f"{self.URL}?{params}", self.timeout)
        if not isinstance(data, dict) or str(data.get("errorCode")) != "0":
            raise TranslationError(f"有道返回错误：{str(data)[:200]}")
        return "\n".join(data.get("translation") or [])


class MyMemoryTranslator(BaseTranslator):
    """MyMemory free API (one request per line, ~500 char limit)."""

    name = "mymemory"
    URL = "https://api.mymemory.translated.net/get"
    inter_page_delay: float = 1.5
    inter_chunk_delay: float = 1.0

    def __init__(self, target_lang: str = "zh-CN", source_lang: str = "ja",
                 timeout: float = 25.0) -> None:
        super().__init__(target_lang=target_lang, timeout=timeout)
        self.source_lang = source_lang

    def _translate_one(self, text: str) -> str:
        params = urllib.parse.urlencode(
            {"q": text[:500], "langpair": f"{self.source_lang}|{self.target_lang}"}
        )
        data = _http_get_json(f"{self.URL}?{params}", self.timeout)
        if not isinstance(data, dict):
            raise TranslationError("MyMemory 返回了意外的数据")
        return str(data.get("responseData", {}).get("translatedText", ""))


_NO_JSON_FORMAT_URLS: set[str] = set()
_NO_REASONING_EFFORT_URLS: set[str] = set()


@dataclass
class AIConfig:
    """One OpenAI-compatible endpoint preset ("一套 API").

    ``name`` is only a label shown in the UI; ``prompt`` carries the style
    requirements plugged into :meth:`AITranslator.system_prompt`.

    ``disable_thinking`` adds ``enable_thinking: false`` to the request body.
    Reasoning models such as the Qwen3 family otherwise spend a long time on a
    chain of thought before answering, which multiplies translation latency.
    """

    base_url: str = "https://api.deepseek.com/v1"
    api_key: str = ""
    model: str = "deepseek-chat"
    temperature: float = 0.3
    timeout: float = 90.0
    name: str = "默认"
    prompt: str = ""
    disable_thinking: bool = False
    max_concurrency: int = 3


_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_HANGUL_RE = re.compile(r"[\uac00-\ud7af]")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_LATIN_RE = re.compile(r"[A-Za-z]")


def infer_source_lang(texts: Sequence[str], fallback: str = "ja") -> str:
    """Infer the actual source language of a text batch from Unicode script counts."""
    joined = " ".join(t for t in texts if t)
    if not joined:
        return fallback
    kana_count = len(_KANA_RE.findall(joined))
    hangul_count = len(_HANGUL_RE.findall(joined))
    cjk_count = len(_CJK_RE.findall(joined))
    latin_count = len(_LATIN_RE.findall(joined))
    non_latin = kana_count + hangul_count + cjk_count
    if latin_count >= 2 and (non_latin == 0 or latin_count > non_latin * 3):
        return "en"
    if hangul_count > 0 and kana_count == 0:
        return "ko"
    if kana_count > 0:
        return "ja"
    return fallback


class AITranslator(BaseTranslator):
    """Any OpenAI-compatible ``/chat/completions`` endpoint."""

    name = "ai"
    inter_page_delay: float = 0.0   # Commercial AI endpoints need no delay

    # Assembled from three parts so a user-supplied style requirement lands
    # *before* the output-format rules instead of trailing them: instructions
    # placed last tend to be outweighed by an earlier default tone.
    DEFAULT_STYLE = "译文要自然、口语化。"
    _LANG_NAMES = {"ja": "日文", "ko": "韩文", "en": "英文", "eng": "英文"}
    _TARGET_NAMES = {"zh-CN": "简体中文", "zh-TW": "繁体中文", "en": "English"}

    def __init__(self, config: AIConfig, target_lang: str = "zh-CN",
                 source_lang: str = "ja") -> None:
        super().__init__(target_lang=target_lang, timeout=config.timeout)
        self.config = config
        self.source_lang = source_lang
        self.max_concurrency = max(1, getattr(config, "max_concurrency", 3))
        self._api_request_count = 0
        self._api_request_count_lock = threading.Lock()
        self._thread_local = threading.local()

    @property
    def thread_request_count(self) -> Optional[int]:
        """Request count for the current thread during its latest translation job."""
        return getattr(self._thread_local, "request_count", None)

    @property
    def api_request_count(self) -> int:
        """Number of AI HTTP request attempts made by this translator instance."""
        with self._api_request_count_lock:
            return self._api_request_count

    def system_prompt(self, source_lang: Optional[str] = None) -> str:
        """Built-in role/format rules with the user's style requirement inside."""
        lang = source_lang or self.source_lang
        src_name = self._LANG_NAMES.get(lang, lang)
        tgt_name = self._TARGET_NAMES.get(self.target_lang, "简体中文")
        if lang in ("en", "eng"):
            rule3 = (
                "3. 英文条漫对白常为全大写，请注意区分专有名词、游戏/奇幻术语与普通口语感叹词，"
                "译文需自然流畅、符合中文条漫阅读语感，避免生硬词对词直译；\n\n"
            )
        else:
            rule3 = (
                "3. 若条目中遇到开头的冒号‘：’或多余句点，通常是竖排省略号的 OCR 误识别，"
                "请按省略号停顿理解并还原为‘……’；\n\n"
            )
        style = (self.config.prompt or "").strip() or self.DEFAULT_STYLE
        override_note = ""
        if lang in ("en", "eng") and "日文" in style:
            override_note = "注意：当前实际待译文本为英文漫画对白，请按英文漫画语境理解并忽略风格说明中提及的日文字样。\n"
        head = (
            f"你是资深的{src_name}漫画翻译与本地化专家。\n\n"
            "【上下文连贯与气泡拆分规则】\n"
            f"用户输入的是按漫画阅读顺序排布的 JSON 字符串数组，来自同一页中的各个对白气泡。\n"
            "1. 连续的条目往往是【同一个完整长句】被分镜气泡拆分后的片段。请务必通读前后所有条目，"
            "结合整页语境理清主谓宾关系、说话人身份及情感语境（如紧张、吐槽、内疚、兴奋等），切勿孤立割裂理解；\n"
            "2. 保持条目数量与顺序完全一致。即使某个条目只是半句话，也请将其翻译为对应的半句自然译文，"
            "严禁合并或丢弃条目；\n"
            f"{rule3}{override_note}"
            "【风格要求（优先于默认语气，必须严格遵守）】\n"
        )
        tail = (
            "\n\n【输出格式】\n"
            f"把用户给出的每一条{src_name}按上面的要求翻译成{tgt_name}，保持条目数量与顺序完全不变，"
            "不要合并或拆分条目，不要加解释。"
            '只输出一个 JSON 对象 `{"translations": ["译文1", ...]}`（数组元素数必须严格等于输入条目数）。'
        )
        return f"{head}{style}{tail}"

    def translate(self, texts: Sequence[str]) -> List[str]:
        self._thread_local.request_count = 0
        items = list(texts)
        if not items:
            return []
        result = self._request(items)
        if len(result) == len(items):
            return result
        # Count mismatch would misalign the pairs; translate one by one instead.
        # The requests are independent, so run them concurrently rather than
        # paying the full round trip once per line.
        workers = min(4, len(items))
        if workers <= 1:
            return [self._single(text) for text in items]
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(self._single, items))

    def _chat(self, items: List[str]) -> str:
        url = self.config.base_url.rstrip("/") + "/chat/completions"
        headers = {"Authorization": f"Bearer {self.config.api_key}"} if self.config.api_key else {}
        use_json_format = url not in _NO_JSON_FORMAT_URLS
        use_reasoning_effort = self.config.disable_thinking and (url not in _NO_REASONING_EFFORT_URLS)
        eff_lang = infer_source_lang(items, self.source_lang)
        sys_prompt = self.system_prompt(source_lang=eff_lang)

        for attempt in range(2):
            payload: dict = {
                "model": self.config.model,
                "temperature": self.config.temperature,
                "messages": [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": json.dumps(items, ensure_ascii=False)},
                ],
            }
            if use_json_format:
                payload["response_format"] = {"type": "json_object"}
            if self.config.disable_thinking:
                payload["enable_thinking"] = False
                if use_reasoning_effort:
                    payload["reasoning_effort"] = "none"

            with self._api_request_count_lock:
                self._api_request_count += 1
            self._thread_local.request_count = getattr(self._thread_local, "request_count", 0) + 1

            try:
                data: Any = _http_post_json(url, payload, headers, self.timeout)
                return str(data["choices"][0]["message"]["content"])
            except TranslationError as exc:
                err_msg = str(exc).lower()
                changed = False
                if use_json_format and ("response_format" in err_msg or "structured" in err_msg):
                    use_json_format = False
                    _NO_JSON_FORMAT_URLS.add(url)
                    changed = True
                if use_reasoning_effort and ("reasoning_effort" in err_msg):
                    use_reasoning_effort = False
                    _NO_REASONING_EFFORT_URLS.add(url)
                    changed = True
                if changed and attempt == 0:
                    continue
                raise
            except (KeyError, IndexError, TypeError) as exc:
                raise TranslationError(f"AI 返回了意外的数据：{str(data)[:300]}") from exc
        raise TranslationError("重试后依然无法获取翻译结果")

    def _request(self, items: List[str]) -> List[str]:
        return _parse_json_array(self._chat(items))

    def _single(self, text: str) -> str:
        content = self._chat([text])
        parsed = _parse_json_array(content)
        return parsed[0] if parsed else content.strip()


def _parse_json_array(content: str) -> List[str]:
    text = (content or "").strip()
    text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    start, end = text.find("["), text.rfind("]")
    if start != -1 and end > start:
        snippet = text[start : end + 1]
        try:
            parsed = json.loads(snippet)
            if isinstance(parsed, list):
                return [str(item).strip() for item in parsed]
        except json.JSONDecodeError:
            # 容错：去除数组尾部多余逗号重试，例如 ["a", "b",]
            fixed = re.sub(r",\s*\]", "]", snippet)
            try:
                parsed = json.loads(fixed)
                if isinstance(parsed, list):
                    return [str(item).strip() for item in parsed]
            except json.JSONDecodeError:
                pass

    # 容错：模型返回字典结构（如 {"translations": [...]} 或 {"0": "...", "1": "..."}）
    dict_start, dict_end = text.find("{"), text.rfind("}")
    if dict_start != -1 and dict_end > dict_start:
        snippet = text[dict_start : dict_end + 1]
        try:
            parsed_dict = json.loads(snippet)
        except json.JSONDecodeError:
            fixed = re.sub(r",\s*\}", "}", snippet)
            try:
                parsed_dict = json.loads(fixed)
            except json.JSONDecodeError:
                parsed_dict = None
        if isinstance(parsed_dict, dict):
            for v in parsed_dict.values():
                if isinstance(v, list):
                    extracted_list: List[str] = []
                    for item in v:
                        if isinstance(item, dict):
                            val = item.get("text") or item.get("translation") or ""
                            extracted_list.append(str(val).strip())
                        else:
                            extracted_list.append(str(item).strip())
                    return extracted_list
            def _sort_key(k: Any):
                nums = re.findall(r"\d+", str(k))
                return (0, int(nums[0])) if nums else (1, str(k))
            sorted_items = sorted(parsed_dict.items(), key=lambda kv: _sort_key(kv[0]))
            return [str(v).strip() for _, v in sorted_items]

    lines = [re.sub(r"^\s*\d+\s*[.、)]\s*", "", ln).strip() for ln in text.splitlines()]
    return [ln for ln in lines if ln]


def _ai_config(data: object) -> AIConfig:
    """Build an :class:`AIConfig` from untrusted JSON, ignoring unknown keys."""
    if not isinstance(data, dict):
        data = {}
    allowed = set(AIConfig.__dataclass_fields__)
    return AIConfig(**{key: value for key, value in data.items() if key in allowed})


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
@dataclass
class TranslationConfig:
    """User-selectable translation settings, persisted as JSON."""

    mode: str = "web"                 # "web" | "ai"
    web_engine: str = "google"        # google | youdao | mymemory
    target_lang: str = "zh-CN"
    source_lang: str = "ja"           # "ja" | "ko" | "en"
    ai: AIConfig = field(default_factory=AIConfig)
    ai_profiles: List[AIConfig] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.ensure_profiles()

    def to_dict(self) -> dict:
        return {
            "mode": self.mode,
            "web_engine": self.web_engine,
            "target_lang": self.target_lang,
            "source_lang": self.source_lang,
            "ai": asdict(self.ai),
            "ai_profiles": [asdict(profile) for profile in self.ai_profiles],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "TranslationConfig":
        data = data or {}
        profiles = [_ai_config(data_item) for data_item in data.get("ai_profiles") or []]
        config = cls(
            mode=data.get("mode", "web"),
            web_engine=data.get("web_engine", "google"),
            target_lang=data.get("target_lang", "zh-CN"),
            source_lang=data.get("source_lang", "ja"),
            ai=_ai_config(data.get("ai")),
            ai_profiles=profiles,
        )
        config.ensure_profiles()
        return config

    def ensure_profiles(self) -> None:
        """Make sure the active AI config is one of the stored profiles."""
        if not self.ai_profiles:
            self.ai_profiles = [self.ai]
            return
        if any(profile is self.ai for profile in self.ai_profiles):
            return
        for profile in self.ai_profiles:
            if profile.name == self.ai.name:
                self.ai = profile
                return
        self.ai_profiles.append(self.ai)

    def unique_profile_name(self, base: str = "新配置") -> str:
        """Return an unused profile name, derived from ``base``."""
        used = {profile.name for profile in self.ai_profiles}
        if base not in used:
            return base
        index = 2
        while f"{base} {index}" in used:
            index += 1
        return f"{base} {index}"

    def save(self, path: str | Path) -> None:
        Path(path).write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )

    @classmethod
    def load(cls, path: str | Path) -> "TranslationConfig":
        path = Path(path)
        if not path.is_file():
            return cls()
        try:
            return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, TypeError, ValueError):
            return cls()

    def build_translator(self, source_lang: Optional[str] = None) -> BaseTranslator:
        """Create the translator selected by this configuration."""
        sl = source_lang or self.source_lang or "ja"
        if self.mode == "ai":
            if not self.ai.api_key:
                raise TranslationError("AI 翻译需要先在「翻译设置」里填写 API Key")
            if not self.ai.model:
                raise TranslationError("AI 翻译需要先填写模型名称")
            return AITranslator(self.ai, target_lang=self.target_lang, source_lang=sl)
        engines = {
            "google": GoogleTranslator,
            "youdao": YoudaoTranslator,
            "mymemory": MyMemoryTranslator,
        }
        translator = engines.get(self.web_engine, GoogleTranslator)
        return translator(target_lang=self.target_lang, source_lang=sl)
