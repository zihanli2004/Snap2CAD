"""Unified OpenAI-compatible Multimodal LLM & Code LLM client with robust JSON/code extraction."""

from __future__ import annotations

import ast
import base64
import json
import logging
import mimetypes
import re
import threading
import time
from pathlib import Path
from typing import Any, Optional

from openai import OpenAI

from app.config import Settings, get_settings

logger = logging.getLogger("snap2cad.llm")


class LLMConfigurationError(RuntimeError):
    """Raised when VLM/Code LLM credentials are missing."""


def encode_image_data_url(image_path: Path) -> str:
    mime, _ = mimetypes.guess_type(str(image_path))
    if not mime:
        mime = "image/jpeg"
    b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _strip_think_blocks(text: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", text or "", flags=re.DOTALL | re.IGNORECASE).strip()
    # Handle truncated unclosed <think> block if present
    if "<think>" in cleaned.lower():
        cleaned = re.sub(r"<think>.*$", "", cleaned, flags=re.DOTALL | re.IGNORECASE).strip()
    return cleaned


def _strip_edge_fences(code: str) -> str:
    """Remove accidental leading ```python / trailing ``` fence lines."""
    lines = code.strip().splitlines()
    while lines and re.match(r"^\s*```(?:python|py)?\s*$", lines[0], flags=re.IGNORECASE):
        lines.pop(0)
    while lines and re.match(r"^\s*```\s*$", lines[-1]):
        lines.pop()
    return "\n".join(lines).strip()


def extract_python_code(raw_text: str) -> str:
    """Extract Python code cleanly from closed/unclosed markdown fences or raw response."""
    text = _strip_think_blocks(raw_text)
    if not text:
        raise ValueError("模型返回为空，未能提取 Python 代码")

    # 1. Prefer explicit closed ```python ... ``` blocks
    py_blocks = re.findall(r"```(?:python|py)\s*\n(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    if py_blocks:
        return max(py_blocks, key=len).strip()

    # 2. Fallback to generic closed ``` ... ``` blocks
    any_blocks = re.findall(r"```\s*\n?(.*?)```", text, flags=re.DOTALL)
    if any_blocks:
        return max(any_blocks, key=len).strip()

    # 3. Handle truncated/unclosed opening fence: ```python\n<code> (no closing ```)
    unclosed = re.search(r"```(?:python|py)?\s*\n(.*)", text, flags=re.DOTALL | re.IGNORECASE)
    if unclosed:
        candidate = _strip_edge_fences(unclosed.group(1))
        if candidate:
            return candidate

    # 4. If raw text already looks like python code (strip any stray edge fence lines)
    if "import cadquery" in text or "PARAMS" in text:
        return _strip_edge_fences(text)

    raise ValueError("未能从模型输出中提取有效的 Python 代码块")


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Robustly parse a JSON object from potentially noisy LLM output."""
    text = _strip_think_blocks(raw_text)
    if not text:
        raise ValueError("模型返回为空，未能提取 JSON")

    # Strip ```json ... ``` fences if present
    fenced = re.findall(r"```(?:json)?\s*\n?(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    candidates = fenced + [text]

    for cand in candidates:
        cand = cand.strip()
        # Direct attempt
        parsed = _try_parse_json(cand)
        if isinstance(parsed, dict):
            return parsed

        # Scan for balanced outermost `{ ... }`
        extracted = _extract_balanced_braces(cand)
        if extracted:
            parsed = _try_parse_json(extracted)
            if isinstance(parsed, dict):
                return parsed

    raise ValueError(f"无法将模型返回解析为合法 JSON 对象: {text[:300]}")


def _try_parse_json(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Remove trailing commas before } or ]
        cleaned = re.sub(r",\s*([}\]])", r"\1", text)
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            return None


def _extract_balanced_braces(text: str) -> Optional[str]:
    start = text.find("{")
    if start == -1:
        return None
    depth = 0
    in_string = False
    escaped = False
    for idx in range(start, len(text)):
        ch = text[idx]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        else:
            if ch == '"':
                in_string = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[start : idx + 1]
    return None


class MultimodalLLMClient:
    """OpenAI-compatible client separating optional Vision (VLM) and Code Reasoning roles."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        # Cache models confirmed not to accept multimodal image_url payloads
        self._text_only_models: set[str] = set()
        self._usage_lock = threading.Lock()
        self._usage: dict[str, int] = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "calls": 0,
            "vlm_calls": 0,
            "code_calls": 0,
        }

    def reset_usage(self) -> None:
        with self._usage_lock:
            for k in self._usage:
                self._usage[k] = 0

    def get_usage(self) -> dict[str, int]:
        with self._usage_lock:
            return dict(self._usage)

    def _record_usage(self, resp: Any, effective_role: str) -> None:
        usage = getattr(resp, "usage", None)
        p_tok = int(getattr(usage, "prompt_tokens", 0) or 0) if usage is not None else 0
        c_tok = int(getattr(usage, "completion_tokens", 0) or 0) if usage is not None else 0
        t_tok = int(getattr(usage, "total_tokens", 0) or (p_tok + c_tok)) if usage is not None else (p_tok + c_tok)
        with self._usage_lock:
            self._usage["prompt_tokens"] += p_tok
            self._usage["completion_tokens"] += c_tok
            self._usage["total_tokens"] += t_tok
            self._usage["calls"] += 1
            if effective_role == "code":
                self._usage["code_calls"] += 1
            else:
                self._usage["vlm_calls"] += 1

    def _get_client_and_model(self, role: str = "vlm") -> tuple[OpenAI, str]:
        if role == "code":
            base_url = self.settings.effective_code_base_url
            api_key = self.settings.effective_code_api_key
            model = self.settings.effective_code_model
        else:
            base_url = self.settings.vlm_base_url.strip()
            api_key = self.settings.vlm_api_key.strip()
            model = self.settings.vlm_model.strip()

        if not api_key or not base_url or not model:
            raise LLMConfigurationError(
                "未配置多模态大模型 API 凭据。请在项目根目录 .env 中设置 VLM_BASE_URL / VLM_API_KEY / VLM_MODEL，"
                "或在前端右上角「模型配置」中临时填写。"
            )

        client = OpenAI(
            base_url=base_url,
            api_key=api_key,
            timeout=float(self.settings.llm_timeout_seconds),
            max_retries=0,
        )
        return client, model

    def _resolve_effective_role(self, role: str, has_images: bool) -> tuple[str, bool]:
        """
        Route code tasks to CODE_LLM_MODEL while keeping VLM for vision tasks.
        Returns `(effective_role, send_images)`:
        - If a dedicated text-only CODE_LLM_MODEL is configured (`code_llm_supports_vision=False`),
          `role='code'` STILL runs on CODE_LLM_MODEL with `send_images=False` because ParserAgent,
          VisionGeometry2D, and VQGA Critic have already translated visual facts into structured text.
        """
        if role != "code" or not self.settings.code_llm_model.strip():
            return role, has_images
        if not has_images:
            return "code", False
        code_model = self.settings.effective_code_model
        if not self.settings.code_llm_supports_vision or code_model in self._text_only_models:
            return "code", False
        return "code", True

    def _get_extra_body(self, effective_role: str) -> Optional[dict[str, Any]]:
        raw_eb = (
            self.settings.code_llm_extra_body_json.strip()
            if (effective_role == "code" and self.settings.code_llm_extra_body_json.strip())
            else self.settings.llm_extra_body_json.strip()
        )
        if not raw_eb:
            return None
        try:
            parsed = json.loads(raw_eb)
            if isinstance(parsed, dict) and parsed:
                return parsed
        except Exception:
            return None
        return None

    @staticmethod
    def _is_vision_unsupported_error(exc: Exception) -> bool:
        msg = str(exc).lower()
        return any(
            tok in msg
            for tok in (
                "only supports text",
                "does not support image",
                "image_url",
                "vision is not supported",
                "multimodal",
                "invalid content type",
            )
        )

    def _chat_completion_with_meta(
        self,
        *,
        system_prompt: str,
        user_text: str,
        image_paths: list[Path] | None = None,
        role: str = "vlm",
        temperature: Optional[float] = None,
        expect_json: bool = False,
        max_tokens_override: Optional[int] = None,
    ) -> tuple[str, str]:
        """Send chat completion and return `(text, finish_reason)` with robust retries & modality fallback."""
        valid_images = [p for p in (image_paths or []) if p and p.exists()]
        effective_role, send_images = self._resolve_effective_role(role, has_images=bool(valid_images))
        if not send_images:
            valid_images = []
        client, model = self._get_client_and_model(effective_role)

        if valid_images:
            content: list[dict[str, Any]] = [{"type": "text", "text": user_text}]
            for img_path in valid_images:
                content.append(
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": encode_image_data_url(img_path),
                            "detail": "high",
                        },
                    }
                )
            user_message: dict[str, Any] = {"role": "user", "content": content}
        else:
            user_message = {"role": "user", "content": user_text}

        messages = [
            {"role": "system", "content": system_prompt},
            user_message,
        ]

        temp = self.settings.llm_temperature if temperature is None else temperature
        max_attempts = max(1, self.settings.llm_max_retries + 1)
        token_budget = max_tokens_override or self.settings.llm_max_tokens
        last_exc: Optional[Exception] = None

        for attempt in range(1, max_attempts + 1):
            try:
                extra_body = self._get_extra_body(effective_role)
                kwargs: dict[str, Any] = {
                    "model": model,
                    "messages": messages,
                    "temperature": temp,
                    "max_tokens": token_budget,
                }
                if extra_body:
                    kwargs["extra_body"] = extra_body
                if expect_json:
                    kwargs["response_format"] = {"type": "json_object"}
                try:
                    resp = client.chat.completions.create(**kwargs)
                except Exception as fmt_exc:
                    # Fallback 1: Text-only code model rejected image_url -> transparently reroute to VLM
                    if effective_role == "code" and valid_images and self._is_vision_unsupported_error(fmt_exc):
                        logger.warning(
                            "Code model %s rejected multimodal image input; falling back to VLM %s.",
                            model,
                            self.settings.vlm_model,
                        )
                        self._text_only_models.add(model)
                        effective_role = "vlm"
                        client, model = self._get_client_and_model("vlm")
                        kwargs["model"] = model
                        vlm_eb = self._get_extra_body("vlm")
                        if vlm_eb:
                            kwargs["extra_body"] = vlm_eb
                        else:
                            kwargs.pop("extra_body", None)
                        resp = client.chat.completions.create(**kwargs)
                    # Fallback 2: Some OpenAI-compatible endpoints don't support response_format=json_object
                    elif expect_json and any(k in str(fmt_exc).lower() for k in ("response_format", "json_object")):
                        kwargs.pop("response_format", None)
                        resp = client.chat.completions.create(**kwargs)
                    else:
                        raise

                self._record_usage(resp, effective_role)
                choice = resp.choices[0]
                finish_reason = str(getattr(choice, "finish_reason", "") or "")
                choice_content = choice.message.content
                if isinstance(choice_content, list):
                    text = "\n".join(
                        part.get("text", "") for part in choice_content if isinstance(part, dict)
                    ).strip()
                else:
                    text = (choice_content or "").strip()

                if not text:
                    if finish_reason == "length":
                        # Reasoning tokens exhausted max_tokens before emitting final content
                        token_budget = min(max(token_budget * 2, 16384), 32768)
                        raise ValueError(f"模型思考耗尽 max_tokens 未输出正文，正在自动扩容至 {token_budget} 重试")
                    raise ValueError("LLM 返回空响应")
                return text, finish_reason
            except LLMConfigurationError:
                raise
            except Exception as exc:
                last_exc = exc
                if attempt < max_attempts:
                    time.sleep(min(2.0 ** attempt, 6.0))
                else:
                    break

        raise RuntimeError(f"调用大模型 API 失败（已重试 {max_attempts} 次）: {last_exc}") from last_exc

    def chat_text(
        self,
        *,
        system_prompt: str,
        user_text: str,
        image_paths: list[Path] | None = None,
        role: str = "vlm",
        temperature: Optional[float] = None,
        expect_json: bool = False,
    ) -> str:
        """Send a text or multimodal chat completion request with automatic retries."""
        text, _ = self._chat_completion_with_meta(
            system_prompt=system_prompt,
            user_text=user_text,
            image_paths=image_paths,
            role=role,
            temperature=temperature,
            expect_json=expect_json,
        )
        return text

    def chat_json(
        self,
        *,
        system_prompt: str,
        user_text: str,
        image_paths: list[Path] | None = None,
        role: str = "vlm",
        temperature: Optional[float] = None,
    ) -> dict[str, Any]:
        """Request a JSON response with automatic repair fallback if initial JSON is malformed."""
        raw = self.chat_text(
            system_prompt=system_prompt,
            user_text=user_text,
            image_paths=image_paths,
            role=role,
            temperature=temperature,
            expect_json=True,
        )
        try:
            return extract_json_object(raw)
        except ValueError:
            repair_raw = self.chat_text(
                system_prompt="你是 JSON 语法修复器。请将输入内容修正为唯一合法的 JSON 对象，只输出 JSON，不要解释。",
                user_text=f"请修复以下 JSON 文本：\n{raw}",
                role="code",
                temperature=0.0,
                expect_json=True,
            )
            return extract_json_object(repair_raw)

    def chat_python_code(
        self,
        *,
        system_prompt: str,
        user_text: str,
        image_paths: list[Path] | None = None,
        role: str = "code",
        temperature: Optional[float] = None,
    ) -> str:
        """Request CadQuery Python code, strip fences safely, and auto-recover from length truncation."""
        raw, finish_reason = self._chat_completion_with_meta(
            system_prompt=system_prompt,
            user_text=user_text,
            image_paths=image_paths,
            role=role,
            temperature=temperature,
            expect_json=False,
        )
        code = extract_python_code(raw)

        # Detect length truncation that broke Python syntax and trigger 1 concise retry
        needs_truncation_retry = False
        if finish_reason == "length":
            try:
                ast.parse(code)
            except SyntaxError:
                needs_truncation_retry = True

        if needs_truncation_retry:
            logger.warning("Detected truncated CadQuery code (finish_reason=length); requesting concise complete retry.")
            concise_prompt = (
                user_text
                + "\n\n【重要提醒】你上一次输出因为代码过长/冗余注释过多在末尾被截断，导致语法不完整。"
                "请精简所有解释性注释，用简洁紧凑的 CadQuery 代码一次性输出完整可运行的 ```python ... ```（保留顶层 PARAMS 与最终 result）。"
            )
            raw2, _ = self._chat_completion_with_meta(
                system_prompt=system_prompt,
                user_text=concise_prompt,
                image_paths=image_paths,
                role=role,
                temperature=temperature,
                expect_json=False,
                max_tokens_override=min(max(self.settings.llm_max_tokens + 4096, 20480), 24576),
            )
            code = extract_python_code(raw2)

        return code
