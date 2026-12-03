"""Resilient Google Gemini structured-generation client with model fallback."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import TypeVar

from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

DEFAULT_MODEL_CHAIN = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.8-flash",
    "gemini-3.7-flash",
]


def _candidate_models(primary_model: str) -> list[str]:
    chain: list[str] = [primary_model]
    for m in DEFAULT_MODEL_CHAIN:
        if m not in chain:
            chain.append(m)
    return chain


def _candidate_keys(primary_key: str) -> list[str]:
    if Path(".env").is_file():
        load_dotenv(".env", override=False)
    keys = [primary_key]
    fallback = os.environ.get("GEMINI_FALLBACK_API_KEY", "").strip()
    if fallback and fallback not in keys:
        keys.append(fallback)
    return keys


def generate_structured(
    *,
    api_key: str,
    model: str,
    prompt: str,
    response_schema: type[T],
    temperature: float = 0.2,
    timeout_ms: int = 75_000,
) -> tuple[T, str]:
    """Call Gemini structured JSON generation with model & key failover.

    Returns:
        Tuple of (parsed Pydantic model instance, model name that succeeded).
    """
    last_err: Exception | None = None
    http_opts = types.HttpOptions(
        timeout=timeout_ms,
        retry_options=types.HttpRetryOptions(attempts=1),
    )
    for round_idx in range(2):
        for key in _candidate_keys(api_key):
            client = genai.Client(api_key=key, http_options=http_opts)
            for candidate_model in _candidate_models(model):
                try:
                    response = client.models.generate_content(
                        model=candidate_model,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            response_mime_type="application/json",
                            response_schema=response_schema,
                            temperature=temperature,
                        ),
                    )
                    parsed_text = response.text
                    if not parsed_text:
                        raise ValueError(f"{candidate_model} returned empty response text")
                    parsed = response_schema.model_validate_json(parsed_text)
                    return parsed, candidate_model
                except Exception as exc:  # noqa: BLE001 - fail over on any transport/API/parse error
                    last_err = exc
                    print(
                        f"      [llm failover] {candidate_model} failed ({type(exc).__name__}); trying next...",
                        flush=True,
                    )
                    continue
        if round_idx == 0:
            time.sleep(4)

    raise RuntimeError(f"All Gemini candidate models failed. Last error: {last_err}")
