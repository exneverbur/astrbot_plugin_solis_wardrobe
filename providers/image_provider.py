"""Relay-API-first image generation & vision abstraction layer.

Supports common relay protocols without logging or leaking secrets:
1. ``openai_chat_image``: ``/v1/chat/completions`` multimodal image generation
2. ``openai_images``: ``/v1/images/generations`` and ``/v1/images/edits``
3. ``gemini_native``: ``/v1beta/models/{model}:generateContent`` native image generation
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import re
from dataclasses import dataclass, field
from typing import Any

import aiohttp

from ..core.media import decode_data_url, normalize_image_bytes

_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)\)")
_DATA_IMG_RE = re.compile(r"data:image/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=\s]+")
_HTTP_IMG_RE = re.compile(r"https?://[^\s\"'<>)]+\.(?:png|jpg|jpeg|webp)(?:\?[^\s\"'<>)]*)?", re.IGNORECASE)

_ASPECT_TO_OPENAI_SIZE = {
    "1:1": "1024x1024",
    "2:3": "1024x1536",
    "3:4": "1024x1536",
    "4:3": "1536x1024",
    "9:16": "1024x1536",
    "16:9": "1536x1024",
}

# Multiples of 16, longest side <= 3840px, total pixels <= 8,294,400 (gpt-image-2.x / OpenAI Images spec)
_ASPECT_TO_OPENAI_SIZE_2K = {
    "1:1": "2048x2048",
    "2:3": "1360x2048",
    "3:4": "1536x2048",
    "4:3": "2048x1536",
    "9:16": "1152x2048",
    "16:9": "2048x1152",
}

_ASPECT_TO_OPENAI_SIZE_4K = {
    "1:1": "2880x2880",
    "2:3": "2336x3504",
    "3:4": "2480x3312",
    "4:3": "3312x2480",
    "9:16": "2160x3840",
    "16:9": "3840x2160",
}


def _resolve_openai_size(aspect: str, resolution: str = "") -> str:
    res = str(resolution or "").strip().upper()
    if res == "4K":
        return _ASPECT_TO_OPENAI_SIZE_4K.get(aspect, "2880x2880")
    if res == "2K":
        return _ASPECT_TO_OPENAI_SIZE_2K.get(aspect, "2048x2048")
    return _ASPECT_TO_OPENAI_SIZE.get(aspect, "1024x1024")


def mask_secret(secret: str) -> str:
    raw = str(secret or "").strip()
    if not raw:
        return ""
    if len(raw) <= 8:
        return "••••"
    return f"••••{raw[-4:]}"


def sanitize_provider_view(cfg: dict[str, Any]) -> dict[str, Any]:
    """Return provider dict with API key redacted for WebUI responses."""
    out = dict(cfg or {})
    raw_key = str(out.get("api_key") or "").strip()
    out["api_key_configured"] = bool(raw_key)
    out["api_key_masked"] = mask_secret(raw_key)
    out["api_key"] = mask_secret(raw_key) if raw_key else ""
    return out


@dataclass
class ProviderConfig:
    protocol: str = "openai_chat_image"
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    timeout_seconds: int = 120
    proxy: str = ""
    extra_headers: dict[str, str] = field(default_factory=dict)
    default_aspect: str = "3:4"
    default_resolution: str = ""
    default_quality: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ProviderConfig":
        raw_res = str(data.get("default_resolution") or "").strip().upper()
        raw_q = str(data.get("default_quality") or "").strip()
        if not raw_res and raw_q.upper() in ("1K", "2K", "4K"):
            raw_res = raw_q.upper()
            raw_q = ""
        return cls(
            protocol=str(data.get("protocol") or "openai_chat_image").strip(),
            base_url=str(data.get("base_url") or "").strip().rstrip("/"),
            api_key=str(data.get("api_key") or "").strip(),
            model=str(data.get("model") or "").strip(),
            timeout_seconds=max(10, int(data.get("timeout_seconds") or 120)),
            proxy=str(data.get("proxy") or "").strip(),
            extra_headers={
                str(k): str(v)
                for k, v in dict(data.get("extra_headers") or {}).items()
                if str(k).strip()
            },
            default_aspect=str(data.get("default_aspect") or "3:4").strip() or "3:4",
            default_resolution=raw_res if raw_res in ("1K", "2K", "4K") else "",
            default_quality=raw_q,
        )


@dataclass
class ImageReference:
    label: str
    raw_bytes: bytes
    mime: str = "image/png"

    def to_data_url(self) -> str:
        b64 = base64.b64encode(self.raw_bytes).decode("ascii")
        return f"data:{self.mime};base64,{b64}"


@dataclass
class ImageGenRequest:
    prompt: str
    negative_prompt: str = ""
    aspect_ratio: str = "3:4"
    resolution: str = ""
    quality: str = ""
    transparent_bg: bool = False
    references: list[ImageReference] = field(default_factory=list)


def _normalize_gemini_image_size(raw: str) -> str:
    val = str(raw or "").strip().upper()
    if val in ("1K", "2K", "4K"):
        return val
    if val in ("HD", "HIGH", "XHIGH", "MAX"):
        return "2K"
    if val in ("STANDARD", "MEDIUM", "LOW"):
        return "1K"
    return ""


def _normalize_openai_quality(raw: str, model: str = "") -> str:
    """Normalize quality value according to OpenAI Images model family (dall-e vs gpt-image)."""
    val = str(raw or "").strip().lower()
    if not val:
        return ""
    is_dalle = "dall-e" in str(model or "").strip().lower()
    if is_dalle:
        if val in ("hd", "high", "xhigh", "max", "2k", "4k"):
            return "hd"
        if val in ("standard", "medium", "low", "1k"):
            return "standard"
        return ""
    # Modern OpenAI Images models (gpt-image-1 / gpt-image-1.5 / gpt-image-2.6 / compatible relays)
    if val in ("auto", "low", "medium", "high", "xhigh", "max"):
        return val
    if val in ("hd", "2k", "4k"):
        return "high"
    if val in ("standard", "1k"):
        return "medium"
    return ""


@dataclass
class ImageGenResult:
    ok: bool
    image_bytes: bytes = b""
    ext: str = "png"
    text: str = ""
    error: str = ""
    provider_label: str = ""
    request_info: dict = field(default_factory=dict)


def _normalize_openai_endpoint(base_url: str, suffix: str) -> str:
    base = base_url.rstrip("/")
    if not base:
        return ""
    if base.endswith(suffix):
        return base
    if base.endswith("/v1"):
        return f"{base}{suffix}"
    if "/v1/" in base:
        return f"{base}{suffix}"
    return f"{base}/v1{suffix}"


def _normalize_gemini_endpoint(base_url: str, model: str) -> str:
    base = base_url.rstrip("/")
    clean_model = model.removeprefix("models/")
    if ":generateContent" in base:
        return base
    if base.endswith("/v1beta") or base.endswith("/v1"):
        return f"{base}/models/{clean_model}:generateContent"
    return f"{base}/v1beta/models/{clean_model}:generateContent"


async def _fetch_image_url(
    session: aiohttp.ClientSession, url: str, *, proxy: str = "", timeout: int = 30
) -> bytes:
    clean = str(url or "").strip()
    if clean.startswith("data:image/"):
        return decode_data_url(clean)
    async with session.get(
        clean,
        proxy=proxy or None,
        timeout=aiohttp.ClientTimeout(total=timeout),
    ) as resp:
        if resp.status >= 400:
            raise RuntimeError(f"图片地址下载失败（HTTP {resp.status}）")
        return await resp.read()


class RelayImageProvider:
    """Async image generation client supporting major relay API protocols."""

    def __init__(self, config: ProviderConfig, *, max_concurrency: int = 2) -> None:
        self.config = config
        self._sem = asyncio.Semaphore(max(1, int(max_concurrency)))

    def validate(self) -> str:
        if not self.config.base_url:
            return "未配置生图供应商接口地址（Base URL）。"
        if not self.config.api_key:
            return "未配置生图供应商 API 密钥。"
        if not self.config.model:
            return "未配置生图模型标识。"
        return ""

    async def generate(self, req: ImageGenRequest) -> ImageGenResult:
        err = self.validate()
        if err:
            return ImageGenResult(ok=False, error=err, provider_label=self.config.model)

        async with self._sem:
            proto = self.config.protocol
            resolution = (req.resolution or self.config.default_resolution or "").strip().upper()
            quality = req.quality or self.config.default_quality
            if proto == "openai_images":
                result = await self._gen_openai_images(req)
                resolution, quality, size = self._image_options(req)
            else:
                size = ""
                if proto == "gemini_native":
                    result = await self._gen_gemini_native(req)
                    resolution = _normalize_gemini_image_size(resolution or quality)
                else:
                    result = await self._gen_openai_chat(req)
            result.request_info = {"protocol": proto, "resolution": resolution, "quality": quality, "size": size}
            return result

    def _image_options(self, req: ImageGenRequest) -> tuple[str, str, str]:
        resolution = (req.resolution or self.config.default_resolution or "").strip().upper()
        quality = (req.quality or self.config.default_quality or "").strip()
        if not resolution and quality.upper() in ("1K", "2K", "4K"):
            resolution = quality.upper()
        size = _resolve_openai_size(req.aspect_ratio or self.config.default_aspect, resolution)
        return resolution, _normalize_openai_quality(quality, self.config.model), size

    async def health_check(self) -> tuple[bool, str]:
        """Lightweight connectivity check against models endpoint or minimal generation."""
        if not self.config.base_url or not self.config.api_key:
            return False, "接口地址或 API 密钥未填写完整。"
        headers = {"Authorization": f"Bearer {self.config.api_key}", **self.config.extra_headers}
        timeout = aiohttp.ClientTimeout(total=min(20, self.config.timeout_seconds))
        proxy = self.config.proxy or None
        try:
            async with aiohttp.ClientSession() as session:
                if self.config.protocol == "gemini_native":
                    base = self.config.base_url.rstrip("/")
                    url = f"{base}/models" if base.endswith(("/v1beta", "/v1")) else f"{base}/v1beta/models"
                    async with session.get(
                        url,
                        params={"key": self.config.api_key},
                        headers=self.config.extra_headers,
                        proxy=proxy,
                        timeout=timeout,
                    ) as resp:
                        if resp.status < 400:
                            return True, f"Gemini 中转接口连通正常（HTTP {resp.status}）。"
                        body = await resp.text()
                        return False, f"接口返回异常（HTTP {resp.status}）：{body[:180]}"
                url = _normalize_openai_endpoint(self.config.base_url, "/models")
                async with session.get(url, headers=headers, proxy=proxy, timeout=timeout) as resp:
                    if resp.status < 400:
                        return True, f"OpenAI 兼容中转接口连通正常（HTTP {resp.status}）。"
                    body = await resp.text()
                    return False, f"接口返回异常（HTTP {resp.status}）：{body[:180]}"
        except Exception as exc:
            return False, f"连接测试失败：{type(exc).__name__}: {exc}"

    async def list_models(self) -> tuple[bool, list[str], str]:
        """Fetch available model IDs from relay /models endpoint for dropdown selection."""
        if not self.config.base_url or not self.config.api_key:
            return False, [], "请先填写接口基地址与 API 密钥。"
        headers = {"Authorization": f"Bearer {self.config.api_key}", **self.config.extra_headers}
        timeout = aiohttp.ClientTimeout(total=min(20, self.config.timeout_seconds))
        proxy = self.config.proxy or None
        try:
            async with aiohttp.ClientSession() as session:
                if self.config.protocol == "gemini_native":
                    base = self.config.base_url.rstrip("/")
                    url = f"{base}/models" if base.endswith(("/v1beta", "/v1")) else f"{base}/v1beta/models"
                    async with session.get(
                        url,
                        params={"key": self.config.api_key},
                        headers=self.config.extra_headers,
                        proxy=proxy,
                        timeout=timeout,
                    ) as resp:
                        raw = await resp.text()
                        if resp.status >= 400:
                            return False, [], f"获取模型列表失败（HTTP {resp.status}）：{raw[:160]}"
                        data = json.loads(raw)
                        models = [
                            str(m.get("name") or "").removeprefix("models/").strip()
                            for m in (data.get("models") or [])
                            if isinstance(m, dict) and str(m.get("name") or "").strip()
                        ]
                        return True, sorted(set(models)), f"已获取 {len(models)} 个模型。"

                url = _normalize_openai_endpoint(self.config.base_url, "/models")
                async with session.get(url, headers=headers, proxy=proxy, timeout=timeout) as resp:
                    raw = await resp.text()
                    if resp.status >= 400:
                        return False, [], f"获取模型列表失败（HTTP {resp.status}）：{raw[:160]}"
                    data = json.loads(raw)
                    models = [
                        str(m.get("id") or "").strip()
                        for m in (data.get("data") or [])
                        if isinstance(m, dict) and str(m.get("id") or "").strip()
                    ]
                    return True, sorted(set(models)), f"已获取 {len(models)} 个模型。"
        except Exception as exc:
            return False, [], f"拉取模型列表异常：{type(exc).__name__}: {exc}"

    # ---------------- Protocol 1: OpenAI Chat Multimodal Image ----------------

    async def _gen_openai_chat(self, req: ImageGenRequest) -> ImageGenResult:
        url = _normalize_openai_endpoint(self.config.base_url, "/chat/completions")
        prompt_text = self._assemble_prompt(req)
        content: list[dict[str, Any]] = []
        for idx, ref in enumerate(req.references, 1):
            if ref.label:
                content.append({"type": "text", "text": f"[参考图 {idx}：{ref.label}]"})
            content.append({"type": "image_url", "image_url": {"url": ref.to_data_url()}})
        content.append({"type": "text", "text": prompt_text})

        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": [{"role": "user", "content": content}],
        }
        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
            **self.config.extra_headers,
        }
        timeout = aiohttp.ClientTimeout(total=self.config.timeout_seconds)
        proxy = self.config.proxy or None

        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(url, json=payload, headers=headers, proxy=proxy, timeout=timeout) as resp:
                    raw_text = await resp.text()
                    if resp.status >= 400:
                        return ImageGenResult(
                            ok=False,
                            error=f"生图请求失败（HTTP {resp.status}）：{raw_text[:220]}",
                            provider_label=self.config.model,
                        )
                    data = json.loads(raw_text)
                img_bytes, note = await self._extract_image_from_chat_response(session, data)
                if not img_bytes:
                    return ImageGenResult(
                        ok=False,
                        error=f"模型未返回有效图片内容：{note[:180]}",
                        text=note,
                        provider_label=self.config.model,
                    )
                clean_bytes, ext = normalize_image_bytes(img_bytes)
                return ImageGenResult(
                    ok=True,
                    image_bytes=clean_bytes,
                    ext=ext,
                    text=note,
                    provider_label=self.config.model,
                )
        except Exception as exc:
            return ImageGenResult(
                ok=False,
                error=f"生图调用异常：{type(exc).__name__}: {exc}",
                provider_label=self.config.model,
            )

    async def _extract_image_from_chat_response(
        self, session: aiohttp.ClientSession, data: dict[str, Any]
    ) -> tuple[bytes, str]:
        proxy = self.config.proxy or ""
        choices = data.get("choices") or []
        if not choices:
            # Some relays return top-level data/images list
            for item in data.get("data") or []:
                if isinstance(item, dict):
                    if item.get("b64_json"):
                        return decode_data_url(str(item["b64_json"])), ""
                    if item.get("url"):
                        return await _fetch_image_url(session, str(item["url"]), proxy=proxy), ""
            return b"", json.dumps(data, ensure_ascii=False)[:200]

        msg = choices[0].get("message") or {}
        # Variant A: message.images list (some OpenRouter / Gemini relays)
        for img_entry in msg.get("images") or []:
            if isinstance(img_entry, dict):
                img_url = str((img_entry.get("image_url") or {}).get("url") or img_entry.get("url") or "")
                if img_url:
                    return await _fetch_image_url(session, img_url, proxy=proxy), ""

        raw_content = msg.get("content")
        texts: list[str] = []
        if isinstance(raw_content, list):
            for part in raw_content:
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "image_url":
                    img_url = str((part.get("image_url") or {}).get("url") or "")
                    if img_url:
                        return await _fetch_image_url(session, img_url, proxy=proxy), "\n".join(texts)
                if part.get("type") == "image" and part.get("data"):
                    return decode_data_url(str(part["data"])), "\n".join(texts)
                if part.get("text"):
                    texts.append(str(part["text"]))
            joined = "\n".join(texts)
        else:
            joined = str(raw_content or "")

        # Variant B: inline data URL in text
        m_data = _DATA_IMG_RE.search(joined)
        if m_data:
            return decode_data_url(m_data.group(0)), joined

        # Variant C: Markdown image URL
        m_md = _MD_IMAGE_RE.search(joined)
        if m_md:
            return await _fetch_image_url(session, m_md.group(1), proxy=proxy), joined

        # Variant D: bare HTTP image link
        m_http = _HTTP_IMG_RE.search(joined)
        if m_http:
            return await _fetch_image_url(session, m_http.group(0), proxy=proxy), joined

        return b"", joined

    # ---------------- Protocol 2: OpenAI Images (/generations & /edits) ----------------

    async def _gen_openai_images(self, req: ImageGenRequest) -> ImageGenResult:
        prompt_text = self._assemble_prompt(req)
        _, openai_q, size = self._image_options(req)
        timeout = aiohttp.ClientTimeout(total=self.config.timeout_seconds)
        proxy = self.config.proxy or None

        try:
            async with aiohttp.ClientSession() as session:
                if req.references:
                    url = _normalize_openai_endpoint(self.config.base_url, "/images/edits")
                    form = aiohttp.FormData()
                    form.add_field("model", self.config.model)
                    form.add_field("prompt", prompt_text)
                    form.add_field("size", size)
                    if openai_q:
                        form.add_field("quality", openai_q)
                    if req.transparent_bg:
                        form.add_field("background", "transparent")
                        form.add_field("output_format", "png")
                    for idx, ref in enumerate(req.references):
                        ext = "png" if "png" in ref.mime else "jpg"
                        form.add_field(
                            "image" if len(req.references) == 1 else "image[]",
                            io.BytesIO(ref.raw_bytes),
                            filename=f"ref_{idx}.{ext}",
                            content_type=ref.mime,
                        )
                    headers = {"Authorization": f"Bearer {self.config.api_key}", **self.config.extra_headers}
                    resp_ctx = session.post(url, data=form, headers=headers, proxy=proxy, timeout=timeout)
                else:
                    url = _normalize_openai_endpoint(self.config.base_url, "/images/generations")
                    payload: dict[str, Any] = {
                        "model": self.config.model,
                        "prompt": prompt_text,
                        "size": size,
                        "response_format": "b64_json",
                    }
                    if openai_q:
                        payload["quality"] = openai_q
                    if req.transparent_bg:
                        payload["background"] = "transparent"
                        payload["output_format"] = "png"
                    headers = {
                        "Authorization": f"Bearer {self.config.api_key}",
                        "Content-Type": "application/json",
                        **self.config.extra_headers,
                    }
                    resp_ctx = session.post(url, json=payload, headers=headers, proxy=proxy, timeout=timeout)

                async with resp_ctx as resp:
                    raw_text = await resp.text()
                    if resp.status >= 400:
                        hint = (
                            "（当前渠道可能不支持原生透明参数 background=transparent，请前往「立绘与画质 → 抠图引擎」更换为其他抠图方式）"
                            if req.transparent_bg
                            else ""
                        )
                        return ImageGenResult(
                            ok=False,
                            error=f"Images 接口失败（HTTP {resp.status}）{hint}：{raw_text[:220]}",
                            provider_label=self.config.model,
                        )
                    data = json.loads(raw_text)

                items = data.get("data") or []
                if not items:
                    return ImageGenResult(ok=False, error="Images 接口未返回图片数据。", provider_label=self.config.model)
                first = items[0]
                if first.get("b64_json"):
                    img_bytes = decode_data_url(str(first["b64_json"]))
                elif first.get("url"):
                    img_bytes = await _fetch_image_url(session, str(first["url"]), proxy=proxy or "")
                else:
                    return ImageGenResult(ok=False, error="Images 响应缺少 b64_json 或 url。", provider_label=self.config.model)
                clean_bytes, ext = normalize_image_bytes(img_bytes)
                return ImageGenResult(
                    ok=True,
                    image_bytes=clean_bytes,
                    ext=ext,
                    text=str(first.get("revised_prompt") or ""),
                    provider_label=self.config.model,
                )
        except Exception as exc:
            return ImageGenResult(
                ok=False,
                error=f"Images 调用异常：{type(exc).__name__}: {exc}",
                provider_label=self.config.model,
            )

    # ---------------- Protocol 3: Gemini Native generateContent ----------------

    async def _gen_gemini_native(self, req: ImageGenRequest) -> ImageGenResult:
        url = _normalize_gemini_endpoint(self.config.base_url, self.config.model)
        parts: list[dict[str, Any]] = []
        for idx, ref in enumerate(req.references, 1):
            if ref.label:
                parts.append({"text": f"[参考图 {idx}：{ref.label}]"})
            parts.append(
                {
                    "inline_data": {
                        "mime_type": ref.mime,
                        "data": base64.b64encode(ref.raw_bytes).decode("ascii"),
                    }
                }
            )
        parts.append({"text": self._assemble_prompt(req)})

        aspect = req.aspect_ratio or self.config.default_aspect
        gemini_size = _normalize_gemini_image_size(
            req.resolution or self.config.default_resolution or req.quality or self.config.default_quality
        )
        image_cfg: dict[str, Any] = {"aspectRatio": aspect}
        if gemini_size:
            image_cfg["imageSize"] = gemini_size
        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "responseModalities": ["TEXT", "IMAGE"],
                "imageConfig": image_cfg,
            },
        }
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self.config.api_key,
            **self.config.extra_headers,
        }
        timeout = aiohttp.ClientTimeout(total=self.config.timeout_seconds)
        proxy = self.config.proxy or None

        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(url, json=payload, headers=headers, proxy=proxy, timeout=timeout) as resp:
                    raw_text = await resp.text()
                    if resp.status >= 400:
                        return ImageGenResult(
                            ok=False,
                            error=f"Gemini 生图接口失败（HTTP {resp.status}）：{raw_text[:220]}",
                            provider_label=self.config.model,
                        )
                    data = json.loads(raw_text)

            candidates = data.get("candidates") or []
            texts: list[str] = []
            for cand in candidates:
                c_parts = ((cand.get("content") or {}).get("parts")) or []
                for p in c_parts:
                    if p.get("text"):
                        texts.append(str(p["text"]))
                    inline = p.get("inlineData") or p.get("inline_data")
                    if isinstance(inline, dict) and inline.get("data"):
                        clean_bytes, ext = normalize_image_bytes(decode_data_url(str(inline["data"])))
                        return ImageGenResult(
                            ok=True,
                            image_bytes=clean_bytes,
                            ext=ext,
                            text="\n".join(texts),
                            provider_label=self.config.model,
                        )
            return ImageGenResult(
                ok=False,
                error=f"Gemini 响应未包含图片数据：{' '.join(texts)[:180]}",
                text="\n".join(texts),
                provider_label=self.config.model,
            )
        except Exception as exc:
            return ImageGenResult(
                ok=False,
                error=f"Gemini 生图异常：{type(exc).__name__}: {exc}",
                provider_label=self.config.model,
            )

    def _assemble_prompt(self, req: ImageGenRequest) -> str:
        lines = [str(req.prompt or "").strip()]
        aspect = str(req.aspect_ratio or "").strip()
        if aspect:
            lines.append(f"推荐画面比例：{aspect}。")
        eff_res = str(req.resolution or self.config.default_resolution or "").strip()
        eff_q = str(req.quality or self.config.default_quality or "").strip()
        if eff_res:
            lines.append(f"输出分辨率档位：{eff_res}。")
        if eff_q:
            lines.append(f"输出画质精度：{eff_q}。")
        if req.negative_prompt:
            lines.append(f"规避要素：{req.negative_prompt.strip()}")
        return "\n".join(line for line in lines if line)


async def describe_image_via_vision(
    vision_cfg: dict[str, Any],
    *,
    prompt: str,
    image_data_url: str,
) -> str:
    """Call OpenAI-compatible multimodal chat completion for garment tagging / persona inference."""
    base_url = str(vision_cfg.get("base_url") or "").strip()
    api_key = str(vision_cfg.get("api_key") or "").strip()
    model = str(vision_cfg.get("model") or "").strip()
    if not base_url or not api_key or not model:
        return ""
    url = _normalize_openai_endpoint(base_url, "/chat/completions")
    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": image_data_url}},
                ],
            }
        ],
        "temperature": 0.2,
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    timeout = aiohttp.ClientTimeout(total=max(10, int(vision_cfg.get("timeout_seconds") or 60)))
    proxy = str(vision_cfg.get("proxy") or "").strip() or None
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(url, json=payload, headers=headers, proxy=proxy, timeout=timeout) as resp:
                if resp.status >= 400:
                    return ""
                data = json.loads(await resp.text())
        choices = data.get("choices") or []
        if not choices:
            return ""
        content = (choices[0].get("message") or {}).get("content")
        if isinstance(content, list):
            return "\n".join(str(x.get("text") or "") for x in content if isinstance(x, dict)).strip()
        return str(content or "").strip()
    except Exception:
        return ""
