
import json
import os
import random
import time
import urllib.error
import urllib.request


class GeminiProvider:

    def __init__(
        self,
        model="gemini-3.5-flash",
        timeout=60,
        max_retries=3
    ):
        self.api_key = os.getenv("GEMINI_API_KEY")

        if not self.api_key:
            raise RuntimeError(
                "La variable GEMINI_API_KEY est absente."
            )

        self.model = model
        self.timeout = timeout
        self.max_retries = max_retries

        self.url = (
            "https://generativelanguage.googleapis.com/"
            f"v1beta/models/{self.model}:generateContent"
        )

    def generate(self, prompt, language="fr"):

        language_instruction = {
            "fr": "Réponds en français.",
            "ar_tn": "Réponds en dialecte tunisien.",
            "arabizi": "Comprends l'Arabizi et réponds en tunisien.",
        }.get(
            language,
            "Réponds dans la langue de la question."
        )

        payload = {
            "systemInstruction": {
                "parts": [{
                    "text": (
                        "Tu es un assistant d'orientation académique "
                        "pour IIT et ISB. Réponds avec précision. "
                        "N'invente jamais des informations officielles. "
                        "Si une information manque, indique-le."
                    )
                }]
            },
            "contents": [{
                "parts": [{
                    "text": (
                        f"{language_instruction}\n\n"
                        f"Question : {prompt}"
                    )
                }]
            }],
            "generationConfig": {
                "temperature": 0.2,
                "maxOutputTokens": 2048
            }
        }

        body = json.dumps(payload).encode("utf-8")

        total_start = time.perf_counter()
        last_attempt_latency = 0

        for attempt in range(self.max_retries + 1):

            attempt_start = time.perf_counter()

            request = urllib.request.Request(
                self.url,
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": self.api_key
                },
                method="POST"
            )

            try:
                with urllib.request.urlopen(
                    request,
                    timeout=self.timeout
                ) as response:

                    data = json.loads(
                        response.read().decode("utf-8")
                    )

                last_attempt_latency = (
                    time.perf_counter() - attempt_start
                )

                candidates = data.get("candidates", [])

                if not candidates:
                    raise RuntimeError(
                        "Gemini n'a retourné aucun candidat."
                    )

                candidate = candidates[0]

                text = "".join(
                    part.get("text", "")
                    for part in candidate
                    .get("content", {})
                    .get("parts", [])
                )

                finish_reason = candidate.get(
                    "finishReason",
                    "UNKNOWN"
                )

                usage = data.get("usageMetadata", {})

                total_latency = (
                    time.perf_counter() - total_start
                )

                return {
                    "text": text,
                    "model": self.model,

                    # Latence réelle ressentie par l'utilisateur,
                    # retries et attentes compris.
                    "latency_seconds": round(
                        total_latency, 3
                    ),

                    "last_attempt_latency_seconds": round(
                        last_attempt_latency, 3
                    ),

                    "prompt_tokens": usage.get(
                        "promptTokenCount", 0
                    ),

                    "completion_tokens": usage.get(
                        "candidatesTokenCount", 0
                    ),

                    # On conserve la valeur officielle de Google.
                    "total_tokens": usage.get(
                        "totalTokenCount", 0
                    ),

                    "thoughts_tokens": usage.get(
                        "thoughtsTokenCount", 0
                    ),

                    "cached_content_tokens": usage.get(
                        "cachedContentTokenCount", 0
                    ),

                    "finish_reason": finish_reason,

                    "truncated": (
                        finish_reason == "MAX_TOKENS"
                    ),

                    "attempts": attempt + 1,
                    "status": (
                        "success" if text.strip()
                        else "empty_response"
                    )
                }

            except urllib.error.HTTPError as error:

                last_attempt_latency = (
                    time.perf_counter() - attempt_start
                )

                error_body = error.read().decode(
                    "utf-8",
                    errors="replace"
                )

                retryable = error.code in (
                    429, 500, 502, 503, 504
                )

                if retryable and attempt < self.max_retries:

                    retry_after = error.headers.get(
                        "Retry-After"
                    )

                    if retry_after:
                        try:
                            delay = float(retry_after)
                        except ValueError:
                            delay = 2 ** (attempt + 1)
                    else:
                        delay = 2 ** (attempt + 1)

                    delay += random.uniform(0, 0.5)
                    time.sleep(delay)
                    continue

                raise RuntimeError(
                    f"Gemini HTTP {error.code}: {error_body}"
                ) from error

            except (TimeoutError, urllib.error.URLError) as error:

                last_attempt_latency = (
                    time.perf_counter() - attempt_start
                )

                if attempt < self.max_retries:
                    delay = (
                        2 ** (attempt + 1)
                        + random.uniform(0, 0.5)
                    )
                    time.sleep(delay)
                    continue

                raise RuntimeError(
                    f"Gemini connection error: {error}"
                ) from error

        raise RuntimeError(
            "Gemini : nombre maximal de tentatives atteint."
        )
