"""
Multi-provider LLM client abstraction.

Wraps Anthropic (Claude) and Google (Gemini) behind a uniform ``LLMClient``
interface so that the extraction pipeline is completely provider-agnostic.

Provider selection
──────────────────
Set **one** environment variable and nothing else changes::

    LLM_PROVIDER=anthropic   # default — uses claude-sonnet-4-20250514
    LLM_PROVIDER=gemini      # uses gemini-3-flash-preview (or GEMINI_MODEL override)

All extraction code calls ``get_llm_client()`` to obtain the active client;
swapping providers requires only a config change, not a code change.

Structured output
─────────────────
Both clients expose a ``complete_json()`` method that guarantees parsed JSON
back to the caller, using the best native mechanism per provider:

  - Anthropic: forced tool-use (``tool_choice: {type: tool, name: ...}``).
    The model is constrained to call exactly one tool, so the response is
    always valid JSON — no markdown fences, no prose preamble.
  - Gemini: ``response_mime_type="application/json"`` only (no
    ``response_schema``).  Constrained decoding with a complex schema causes
    premature truncation in Flash models; the schema is communicated via the
    system prompt instead.  On ``MAX_TOKENS`` finish reason the token budget
    is doubled and the call retried automatically.

Logging
───────
Every LLM call emits a structured INFO log with:
  ``provider``, ``model``, ``input_tokens``, ``output_tokens``, ``elapsed_ms``

The caller layer (character_extractor, coreference) adds ``chapter_number``
and call-site context to the log record via ``logging.LoggerAdapter``.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from app.config import get_settings  # module-level so tests can patch it

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Rate-limit retry configuration
# ---------------------------------------------------------------------------

_RL_MAX_RETRIES = 5          # max retries for transient rate-limit / overload errors
_RL_BASE_DELAY  = 2.0        # first retry delay (seconds)
_RL_MAX_DELAY   = 120.0      # cap per-retry sleep


def _rl_sleep(attempt: int) -> float:
    """Return the sleep duration for retry *attempt* (1-based) and sleep."""
    delay = min(_RL_BASE_DELAY * (2 ** (attempt - 1)), _RL_MAX_DELAY)
    logger.warning(
        "LLM rate-limit / overload — retry %d/%d in %.0fs.",
        attempt, _RL_MAX_RETRIES, delay,
    )
    time.sleep(delay)
    return delay


# ---------------------------------------------------------------------------
# Shared data types
# ---------------------------------------------------------------------------


@dataclass
class LLMResponse:
    """
    Normalised response returned by every ``LLMClient.complete*()`` call.

    Attributes
    ----------
    content:
        Raw text content of the model's response.  For ``complete_json()``
        this is always a valid JSON string (the caller receives it pre-parsed
        as a ``dict``).
    input_tokens:
        Number of tokens in the prompt (provider-specific counting).
    output_tokens:
        Number of tokens in the completion.
    model:
        The exact model identifier used (may differ from the requested ID
        if the provider aliases names).
    elapsed_ms:
        Wall-clock time for the API round-trip in milliseconds.
    provider:
        Provider name: ``"anthropic"`` or ``"gemini"``.
    """

    content: str
    input_tokens: int
    output_tokens: int
    model: str
    elapsed_ms: float
    provider: str

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


# ---------------------------------------------------------------------------
# Protocol (interface)
# ---------------------------------------------------------------------------


@runtime_checkable
class LLMClient(Protocol):
    """
    Uniform interface for LLM completions.

    Implementors: ``AnthropicLLMClient``, ``GeminiLLMClient``.
    """

    @property
    def model_id(self) -> str:
        """The model identifier string sent to the API."""
        ...

    @property
    def provider_name(self) -> str:
        """Short provider label: ``"anthropic"`` or ``"gemini"``."""
        ...

    def complete(
        self,
        system: str,
        messages: list[dict[str, str]],
        *,
        max_tokens: int = 4096,
        temperature: float = 0.0,
    ) -> LLMResponse:
        """
        Plain-text completion.

        Parameters
        ----------
        system:
            System / instruction prompt.
        messages:
            Conversation history as ``[{"role": "user"|"assistant", "content": "..."}]``.
        max_tokens:
            Maximum tokens to generate.
        temperature:
            Sampling temperature.  Use 0.0 for deterministic extraction.
        """
        ...

    def complete_json(
        self,
        system: str,
        messages: list[dict[str, str]],
        tool_name: str,
        tool_description: str,
        tool_schema: dict[str, Any],
        *,
        max_tokens: int = 4096,
    ) -> tuple[dict[str, Any], LLMResponse]:
        """
        Structured JSON completion.

        Uses the provider's best mechanism for guaranteed JSON output:
          - Anthropic: forced tool-use
          - Gemini: response_mime_type + response_schema

        Returns
        -------
        tuple[dict, LLMResponse]
            Parsed JSON dict (already validated to be a dict) and metadata.
        """
        ...


# ---------------------------------------------------------------------------
# Anthropic implementation
# ---------------------------------------------------------------------------


class AnthropicLLMClient:
    """
    LLM client backed by the Anthropic Messages API.

    Reads ``ANTHROPIC_API_KEY`` from settings.  Default model:
    ``claude-sonnet-4-20250514`` (overridable via ``EXTRACTION_MODEL``).
    """

    def __init__(self, api_key: str, model: str) -> None:
        import anthropic as _anthropic  # local import keeps dep optional

        self._client = _anthropic.Anthropic(api_key=api_key)
        self._model = model

    @property
    def model_id(self) -> str:
        return self._model

    @property
    def provider_name(self) -> str:
        return "anthropic"

    def complete(
        self,
        system: str,
        messages: list[dict[str, str]],
        *,
        max_tokens: int = 4096,
        temperature: float = 0.0,
    ) -> LLMResponse:
        import anthropic as _anthropic

        for attempt in range(1, _RL_MAX_RETRIES + 1):
            try:
                t0 = time.perf_counter()
                response = self._client.messages.create(
                    model=self._model,
                    system=system,
                    messages=messages,  # type: ignore[arg-type]
                    max_tokens=max_tokens,
                    temperature=temperature,
                )
                elapsed_ms = (time.perf_counter() - t0) * 1000

                text = "".join(
                    block.text
                    for block in response.content
                    if hasattr(block, "text")
                )
                result = LLMResponse(
                    content=text,
                    input_tokens=response.usage.input_tokens,
                    output_tokens=response.usage.output_tokens,
                    model=response.model,
                    elapsed_ms=elapsed_ms,
                    provider="anthropic",
                )
                _log_call(result, extra={})
                return result

            except (_anthropic.RateLimitError, _anthropic.OverloadedError):
                if attempt == _RL_MAX_RETRIES:
                    raise
                _rl_sleep(attempt)

    def complete_json(
        self,
        system: str,
        messages: list[dict[str, str]],
        tool_name: str,
        tool_description: str,
        tool_schema: dict[str, Any],
        *,
        max_tokens: int = 4096,
    ) -> tuple[dict[str, Any], LLMResponse]:
        """
        Use forced tool-use to guarantee structured JSON output.

        Anthropic's tool-use API constrains the model to call exactly one
        named tool; the ``input`` field of the resulting ToolUseBlock is
        already a parsed dict — no JSON decoding needed.
        """
        import anthropic as _anthropic

        tool: dict[str, Any] = {
            "name": tool_name,
            "description": tool_description,
            "input_schema": tool_schema,
        }

        for attempt in range(1, _RL_MAX_RETRIES + 1):
            try:
                t0 = time.perf_counter()
                response = self._client.messages.create(
                    model=self._model,
                    system=system,
                    messages=messages,  # type: ignore[arg-type]
                    tools=[tool],  # type: ignore[list-item]
                    tool_choice={"type": "tool", "name": tool_name},
                    max_tokens=max_tokens,
                )
                elapsed_ms = (time.perf_counter() - t0) * 1000

                # Extract the tool call input (Anthropic guarantees exactly one).
                parsed: dict[str, Any] = {}
                for block in response.content:
                    if hasattr(block, "type") and block.type == "tool_use":
                        parsed = block.input  # type: ignore[assignment]
                        break
                else:
                    raise ValueError(
                        f"Anthropic tool-use response contained no tool_use block. "
                        f"Stop reason: {response.stop_reason}. "
                        f"Raw content: {response.content!r}"
                    )

                content_str = json.dumps(parsed)
                result = LLMResponse(
                    content=content_str,
                    input_tokens=response.usage.input_tokens,
                    output_tokens=response.usage.output_tokens,
                    model=response.model,
                    elapsed_ms=elapsed_ms,
                    provider="anthropic",
                )
                _log_call(result, extra={"tool": tool_name})
                return parsed, result

            except (_anthropic.RateLimitError, _anthropic.OverloadedError):
                if attempt == _RL_MAX_RETRIES:
                    raise
                _rl_sleep(attempt)


# ---------------------------------------------------------------------------
# Gemini implementation
# ---------------------------------------------------------------------------


class GeminiLLMClient:
    """
    LLM client backed by the Google Gemini API (``google-genai`` SDK).

    Requires ``pip install google-genai`` (optional dep; see pyproject.toml).
    Reads ``GOOGLE_API_KEY`` from settings.  Default model: ``gemini-3-flash-preview``.
    """

    def __init__(self, api_key: str, model: str) -> None:
        try:
            from google import genai as _genai  # type: ignore[import]
        except ImportError as exc:
            raise ImportError(
                "google-genai is required for Gemini support. "
                "Install it with: pip install 'narrativegraph-backend[gemini]'"
            ) from exc

        self._client = _genai.Client(api_key=api_key)
        self._model = model

    @property
    def model_id(self) -> str:
        return self._model

    @property
    def provider_name(self) -> str:
        return "gemini"

    @staticmethod
    def _is_quota_error(exc: Exception) -> bool:
        """Return True if *exc* is a Gemini quota / resource-exhausted error."""
        msg = str(exc).lower()
        return "quota" in msg or "resource_exhausted" in msg or "429" in msg

    def complete(
        self,
        system: str,
        messages: list[dict[str, str]],
        *,
        max_tokens: int = 4096,
        temperature: float = 0.0,
    ) -> LLMResponse:
        from google.genai import types as _types  # type: ignore[import]

        contents = _build_gemini_contents(messages)

        for attempt in range(1, _RL_MAX_RETRIES + 1):
            try:
                t0 = time.perf_counter()
                response = self._client.models.generate_content(
                    model=self._model,
                    contents=contents,
                    config=_types.GenerateContentConfig(
                        system_instruction=system,
                        max_output_tokens=max_tokens,
                        temperature=temperature,
                    ),
                )
                elapsed_ms = (time.perf_counter() - t0) * 1000

                text = response.text or ""
                usage = response.usage_metadata
                result = LLMResponse(
                    content=text,
                    input_tokens=usage.prompt_token_count or 0,
                    output_tokens=usage.candidates_token_count or 0,
                    model=self._model,
                    elapsed_ms=elapsed_ms,
                    provider="gemini",
                )
                _log_call(result, extra={})
                return result

            except Exception as exc:  # noqa: BLE001
                if self._is_quota_error(exc):
                    if attempt == _RL_MAX_RETRIES:
                        raise
                    _rl_sleep(attempt)
                else:
                    raise

    def complete_json(
        self,
        system: str,
        messages: list[dict[str, str]],
        tool_name: str,
        tool_description: str,
        tool_schema: dict[str, Any],
        *,
        max_tokens: int = 4096,
    ) -> tuple[dict[str, Any], LLMResponse]:
        """
        Use ``response_mime_type="application/json"`` for constrained output.

        We intentionally do NOT pass ``response_schema`` to Gemini: constrained
        decoding with a complex schema causes premature output truncation
        (the model stops mid-string well below ``max_output_tokens``).
        The schema is communicated via the system prompt instead.

        On ``MAX_TOKENS`` finish reason we double the token budget and retry
        rather than surfacing an opaque JSON parse error.
        """
        from google.genai import types as _types  # type: ignore[import]

        contents = _build_gemini_contents(messages)
        current_max_tokens = max_tokens

        for attempt in range(1, _RL_MAX_RETRIES + 1):
            try:
                t0 = time.perf_counter()
                response = self._client.models.generate_content(
                    model=self._model,
                    contents=contents,
                    config=_types.GenerateContentConfig(
                        system_instruction=system,
                        max_output_tokens=current_max_tokens,
                        temperature=0.0,
                        response_mime_type="application/json",
                    ),
                )
                elapsed_ms = (time.perf_counter() - t0) * 1000

                # Detect truncation before attempting to parse.
                finish_reason = None
                if response.candidates:
                    finish_reason = str(response.candidates[0].finish_reason)
                if finish_reason and "MAX_TOKENS" in finish_reason:
                    current_max_tokens = min(current_max_tokens * 2, 32768)
                    logger.warning(
                        "Gemini output truncated (MAX_TOKENS) for tool=%s — "
                        "retrying with max_output_tokens=%d",
                        tool_name,
                        current_max_tokens,
                    )
                    continue

                text = response.text or "{}"
                usage = response.usage_metadata
                try:
                    raw: Any = json.loads(text)
                except json.JSONDecodeError as exc:
                    raise ValueError(
                        f"Gemini returned invalid JSON: {exc}. "
                        f"finish_reason={finish_reason!r}. "
                        f"Raw text (first 500 chars): {text[:500]!r}"
                    ) from exc

                # Without response_schema Gemini sometimes returns a bare array
                # instead of the expected {"key": [...]} object.  Wrap it using
                # the first required array-typed property from the schema.
                if isinstance(raw, list):
                    props = tool_schema.get("properties", {})
                    array_key = next(
                        (
                            k for k in tool_schema.get("required", [])
                            if props.get(k, {}).get("type") == "array"
                        ),
                        tool_schema.get("required", ["items"])[0],
                    )
                    raw = {array_key: raw}

                parsed: dict[str, Any] = raw

                result = LLMResponse(
                    content=text,
                    input_tokens=usage.prompt_token_count or 0,
                    output_tokens=usage.candidates_token_count or 0,
                    model=self._model,
                    elapsed_ms=elapsed_ms,
                    provider="gemini",
                )
                _log_call(result, extra={"tool": tool_name})
                return parsed, result

            except Exception as exc:  # noqa: BLE001
                if self._is_quota_error(exc):
                    if attempt == _RL_MAX_RETRIES:
                        raise
                    _rl_sleep(attempt)
                else:
                    raise


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------


def get_llm_client(provider: str | None = None) -> LLMClient:
    """
    Return a configured LLM client for the active provider.

    Provider is resolved in this order:
      1. Explicit *provider* argument (for testing / overrides).
      2. ``settings.llm_provider`` (set via ``LLM_PROVIDER`` env var).

    This is the single integration point — every extractor calls this and
    uses the returned client without knowing which provider is active.

    Raises
    ------
    ValueError
        If the provider name is unrecognised.
    RuntimeError
        If the required API key for the selected provider is not set.
    """
    settings = get_settings()
    active = (provider or settings.llm_provider).lower().strip()

    if active == "anthropic":
        return AnthropicLLMClient(
            api_key=settings.anthropic_api_key,
            model=settings.extraction_model,
        )

    if active == "gemini":
        if not settings.google_api_key:
            raise RuntimeError(
                "LLM_PROVIDER=gemini but GOOGLE_API_KEY is not set. "
                "Add GOOGLE_API_KEY to your .env file."
            )
        return GeminiLLMClient(
            api_key=settings.google_api_key,
            model=settings.gemini_model,
        )

    raise ValueError(
        f"Unknown LLM provider {active!r}. "
        "Supported values: 'anthropic', 'gemini'."
    )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _log_call(response: LLMResponse, extra: dict[str, Any]) -> None:
    """Emit a structured INFO log for every LLM round-trip."""
    logger.info(
        "LLM call completed",
        extra={
            "provider": response.provider,
            "model": response.model,
            "input_tokens": response.input_tokens,
            "output_tokens": response.output_tokens,
            "total_tokens": response.total_tokens,
            "elapsed_ms": round(response.elapsed_ms, 1),
            **extra,
        },
    )


def _build_gemini_contents(messages: list[dict[str, str]]) -> list[dict[str, Any]]:
    """
    Convert the standard ``[{"role": ..., "content": ...}]`` message list to
    the Gemini ``contents`` format (``[{"role": ..., "parts": [...]}]``).

    Gemini uses ``"model"`` for assistant turns; OpenAI/Anthropic use
    ``"assistant"``.
    """
    result = []
    for msg in messages:
        role = msg["role"]
        if role == "assistant":
            role = "model"
        result.append({"role": role, "parts": [{"text": msg["content"]}]})
    return result
