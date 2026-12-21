
import asyncio
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from lingua import Language, LanguageDetectorBuilder


logging.basicConfig(level=logging.INFO,
                    )#format="%(levelname)-8s %(name)-12s %(message)s")
                    #format="%(asctime)s.%(msecs)03dZ %(levelname)s %(name)s: %(message)s", datefmt="%Y-%m-%dT%H:%M:%S")
log = logging.getLogger("tts-router")

#CONFIG_FILE = Path("/app/config.json")
VOICES_FILE: Path = Path("/app/config/voices.json")

# Only load the two languages we actually need.
detector = LanguageDetectorBuilder.from_languages(
    Language.ENGLISH,
    Language.GERMAN
).build()

LANGUAGE_CODES = {
    Language.ENGLISH: "en",
    Language.GERMAN: "de"
}

import os

def load_config():
    return {
        "backends": {
            "en": os.environ.get("TTSR_PTTS_BACKEND_EN", "http://ptts-en:8880"),
            "de": os.environ.get("TTSR_PTTS_BACKEND_DE", "http://ptts-de:8880")
        },
        "fallback_language":        os.environ.get("TTSR_FALLBACK_LANGUAGE", "en"),
        "minimum_confidence": float(os.environ.get("TTSR_MIN_CONFIDENCE", "0.60")),
        "minimum_margin":     float(os.environ.get("TTSR_MINIMUM_MARGIN", "0.15")),
        "timeout_seconds":    float(os.environ.get("TTSR_TIMEOUT", "600"))
    }


        #VOICES_FILE.write_text(json.dumps({"defaults": {}, "users": {}}), encoding="utf-8")
def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))

def check_voices_file():
    if not VOICES_FILE.exists():
        log.warning("Voices file %s does not exist, creating default file", VOICES_FILE)
        VOICES_FILE.write_text(Path("/app/voices.json").read_text(encoding="utf-8"), encoding="utf-8")
    else:
        try:
            json.loads(VOICES_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            log.warning("Voices file %s is invalid JSON, exiting.", VOICES_FILE)
            exit(1)




@asynccontextmanager
async def lifespan(app: FastAPI):
    config = load_config()
    check_voices_file()
    app.state.config = config
    app.state.client = httpx.AsyncClient(
        timeout=httpx.Timeout(
            config["timeout_seconds"],
            connect=10
        )
    )
    log.info("TTS router started")
    yield
    await app.state.client.aclose()


app = FastAPI(
    title="Gradium TTS Router",
    lifespan=lifespan
)


def error_response(status: int, message: str, param=None):
    return JSONResponse(
        status_code=status,
        content={
            "error": {
                "message": message,
                "type": "invalid_request_error",
                "param": param,
                "code": None
            }
        }
    )


def detect_language(text: str, config: dict):
    fallback = config["fallback_language"]

    if not text.strip():
        return fallback

    scores = detector.compute_language_confidence_values(text)

    if not scores:
        return fallback

    best = scores[0]
    second = scores[1] if len(scores) > 1 else None

    language = LANGUAGE_CODES.get(best.language)

    if language is None:
        return fallback

    minimum = config.get("minimum_confidence", 0.60)
    margin = config.get("minimum_margin", 0.15)

    if best.value < minimum:
        return fallback

    if second and best.value - second.value < margin:
        return fallback

    return language


def normalize_language(value):
    value = str(value).strip().lower()

    if value in ("default", "none", ""):
        return None

    # Accept language tags such as de-DE and en-US.
    return value.replace("_", "-").split("-")[0]


def get_voice(language: str, email: str | None):
    preferences = load_json(VOICES_FILE)
    voice = preferences.get("defaults", {}).get(language, "default")

    if email:
        email = email.strip().casefold()
        user_preferences = preferences.get("users", {}).get(email, {})
        if not user_preferences.get(language):
            log.info("No voice preference set for user %s in language %s, using default voice.", email, language)
        voice = user_preferences.get(language, voice)

    return voice


def get_email(request: Request):
    log.info("Request headers: %s", request.headers)
    email = request.headers.get(
        "X-OpenWebUI-User-Email"
    )
    return email.strip().casefold() if email else None


@app.get("/voices")
async def voices():
    """Combined voice catalog, grouped by language."""

    config = app.state.config
    client = app.state.client
    preferences = load_json(VOICES_FILE)

    async def get_catalog(language, url):
        response = await client.get(
            f"{url.rstrip('/')}/v1/audio/voices"
        )
        response.raise_for_status()
        return language, response.json()

    results = await asyncio.gather(
        *[
            get_catalog(lang, url)
            for lang, url in config["backends"].items()
        ],
        return_exceptions=True
    )

    catalog = {}

    for result in results:
        if isinstance(result, BaseException):
            continue

        language, data = result
        catalog[language] = {
            "voices": data.get("voices", []),
            "aliases": data.get("aliases", {}),
            "default": preferences.get(
                "defaults", {}
            ).get(language, "default")
        }

    return {"languages": catalog}


@app.get("/v1/audio/voices")
async def openai_voices():
    """OpenAI-compatible combined voice list."""

    result = await voices()
    combined = set()
    aliases = {}

    for language_data in result["languages"].values():
        combined.update(language_data["voices"])
        aliases.update(language_data["aliases"])

    return {
        "voices": sorted(combined),
        "aliases": aliases
    }


@app.post("/v1/audio/speech")
async def speech(request: Request):
    config = app.state.config
    client = app.state.client

    try:
        body = await request.json()
    except Exception:
        return error_response(400, "Invalid JSON request")

    if not isinstance(body, dict):
        return error_response(400, "Expected a JSON object")

    text = body.get("input")

    if not isinstance(text, str) or not text.strip():
        return error_response(
            400, "Missing or empty input", "input"
        )

    if len(text) > 4096:
        return error_response(
            400, "Input exceeds 4096 characters", "input"
        )

    # Explicit language takes precedence over detection.
    requested_language = body.get("language")

    if requested_language is not None:
        language = normalize_language(requested_language)
    else:
        language = None

    if language is None:
        language = await asyncio.to_thread(
            detect_language, text, config
        )
        # Let the backend use its configured PTTS_LANG.
        body.pop("language", None)

    backends = config["backends"]

    if language not in backends:
        return error_response(
            400,
            f"Unsupported language '{language}'. "
            f"Available: {', '.join(backends.keys())}",
            "language"
        )

    email = get_email(request)
    voice = get_voice(language, email)

    # The configured preference always takes precedence.
    body["voice"] = voice

    backend = backends[language]
    url = f"{backend.rstrip('/')}/v1/audio/speech"

    log.info(
        "Routing TTS request: language=%s user=%s voice=%s",
        language,
        email or "unknown",
        voice
    )

    try:
        upstream_request = client.build_request(
            "POST",
            url,
            json=body
        )

        upstream = await client.send(
            upstream_request,
            stream=True
        )

    except httpx.RequestError as exc:
        log.error("Backend connection failed: %s", exc)
        return error_response(
            502, "Could not connect to Gradium backend"
        )

    if upstream.status_code >= 400:
        content = await upstream.aread()
        status = upstream.status_code
        headers = {}

        if "content-type" in upstream.headers:
            headers["content-type"] = upstream.headers["content-type"]

        await upstream.aclose()

        return Response(
            content=content,
            status_code=status,
            headers=headers
        )

    response_headers = {}

    for name in (
        "content-type",
        "content-length",
        "content-disposition",
        "cache-control"
    ):
        if name in upstream.headers:
            response_headers[name] = upstream.headers[name]

    async def stream_audio():
        try:
            async for chunk in upstream.aiter_raw():
                yield chunk
        finally:
            await upstream.aclose()

    return StreamingResponse(
        stream_audio(),
        status_code=upstream.status_code,
        headers=response_headers
    )
