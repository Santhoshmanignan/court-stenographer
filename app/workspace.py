"""Local recovery, revision history, retained microphone clips and service checks."""
import asyncio
import hashlib
import json
import uuid
import wave
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from google import genai
from google.genai import types
from starlette.responses import JSONResponse, Response

from . import storage, protection, gemini_service as gemini


def workspace_dir(case_id):
    name = hashlib.sha256(case_id.encode()).hexdigest()
    directory = storage.current_path(storage.DATA_DIR) / "workspaces" / name
    directory.mkdir(parents=True, exist_ok=True)
    return directory


async def workspace(request):
    directory = workspace_dir(request.query_params.get("case", ""))
    path = directory / "draft.json"
    if request.method == "GET":
        draft = json.loads(protection.read(path)) if path.exists() else {}
        return JSONResponse(draft)
    draft = await request.json()
    if path.exists():
        previous = json.loads(protection.read(path))
        if previous.get("version") != draft.get("version"):
            return JSONResponse({"error": "Another window updated this draft. Save a copy before switching."}, 409)
    draft["version"] = uuid.uuid4().hex
    storage._write_json(path, draft)
    return JSONResponse({"version": draft["version"]})


async def clips(request):
    directory = workspace_dir(request.query_params.get("case", ""))
    if request.method == "POST":
        data = await request.body()
        if not data or len(data) > 128 * 1024**2:
            return JSONResponse({"error": "Choose a recording up to 128 MB."}, 400)
        suffix = ".m4a" if request.headers.get("content-type", "").startswith("audio/mp4") else ".webm"
        name = datetime.now().strftime("%Y-%m-%d_%H-%M-%S-%f") + suffix
        storage._atomic_write(directory / name, protection.seal(data))
    files = {p.name: p for p in directory.iterdir() if p.suffix in (".webm", ".m4a")}
    name = request.query_params.get("name")
    if name:
        if name not in files:
            return Response(status_code=404)
        if request.method == "DELETE":
            files[name].unlink()
            del files[name]
        else:
            return Response(protection.read(files[name]), media_type="audio/mp4" if name.endswith(".m4a") else "audio/webm",
                            headers={"Cache-Control": "no-store"})
    return JSONResponse({"clips": sorted(files, reverse=True)})


async def document_error(request, exc):
    return JSONResponse({"error": str(exc), "backups": [p.name for p in storage.document_backups()]}, 503)


async def revisions(request):
    if request.method == "POST":
        body = await request.json()
        try:
            storage.list_documents()
        except storage.DocumentError:
            pass
        else:
            return JSONResponse({"error": "The working register is readable."}, 409)
        try:
            storage.restore_documents(body["name"])
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, 400)
        return JSONResponse({"ok": True})
    doc_id = request.query_params.get("id")
    versions = {}
    for path in storage.document_backups():
        try:
            rows = storage.document_rows(path)
        except storage.DocumentError:
            continue
        for row in rows:
            if row["id"] == doc_id:
                versions.setdefault(row.get("revision", 1), row)
    return JSONResponse({"versions": list(versions.values())})


def _check_text(key, model):
    # Keep the owning client alive until the worker finishes the request.
    timeout = 20000 if model == gemini.FAST_MODEL else 90000
    with genai.Client(api_key=key, http_options={"timeout": timeout, "retry_options": {"attempts": 1}}) as client:
        return client.interactions.create(model=model, input="Reply OK.", store=False).output_text


async def test_model(request):
    settings = storage.get_settings_raw()
    if settings["local_only"] or not settings["resolved_api_key"]:
        return JSONResponse({"error": "Cloud checks require a saved key and cloud processing."}, 403)
    key = settings["resolved_api_key"]
    kind = (await request.json()).get("kind")
    try:
        if kind == "live":
            config = types.LiveConnectConfig(response_modalities=["TEXT"],
                input_audio_transcription=types.AudioTranscriptionConfig(mode="VERBATIM", language_codes=["en-IN"]))
            with genai.Client(api_key=key, http_options={"api_version": "v1beta"}) as client:
                async with asyncio.timeout(20), client.aio as aio:
                    async with aio.live.connect(model=gemini.LIVE_TRANSCRIBE_MODEL, config=config):
                        return JSONResponse({"message": "Live connection opened."})
        if kind == "audio":
            with TemporaryDirectory() as temp:
                path = Path(temp) / "silence.wav"
                with wave.open(str(path), "wb") as sample:
                    sample.setparams((1, 2, 16000, 0, "NONE", ""))
                    sample.writeframes(bytes(32000))
                result = await asyncio.to_thread(gemini.transcribe_audio_file, key, path)
                return JSONResponse({"message": result.get("error") or "Test audio accepted."})
        model = gemini.FAST_MODEL if kind == "key" else settings["text_model"]
        result = await asyncio.to_thread(_check_text, key, model)
        return JSONResponse({"message": "Text received." if result else "Empty response."})
    except TimeoutError:
        return JSONResponse({"message": "Gemini did not respond in time. Please retry the check."})
    except Exception as exc:
        return JSONResponse({"message": gemini._friendly_error(exc).replace(key, "[redacted]")})
