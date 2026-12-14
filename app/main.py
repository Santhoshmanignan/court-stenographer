"""Starlette + Uvicorn web server for the Court Stenographer Assistant."""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket

from . import protection, workspace, docx_exporter, gemini_service, legal_formatter, storage

STATIC_DIR = Path(__file__).resolve().parent / "static"


live_sessions = protection.live_connections


async def register_error(_request: Request, exc: storage.RegisterError) -> JSONResponse:
    return JSONResponse({"ok": False, "error": str(exc),
                         "backups": [p.name for p in storage.case_backups()]}, status_code=503)


def local_only_response() -> JSONResponse:
    return JSONResponse({"ok": False, "error": "Local only is on. Cloud processing is disabled."},
                        status_code=403)


def download_headers(filename: str) -> dict[str, str]:
    fallback = filename if filename.isascii() else "Court_Document" + Path(filename).suffix
    return {"Content-Disposition": f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename)}"}


async def api_health(_request: Request) -> JSONResponse:
    settings = storage.get_public_settings()
    cases = storage.list_cases()
    docs = storage.list_documents()
    pending_statuses = {"Draft", "Needs Proofread"}
    pending_review_count = sum(
        1 for doc in docs if str(doc.get("status") or "").strip() in pending_statuses
    )
    return JSONResponse(
        {
            "ok": True,
            "api_key_configured": settings["api_key_configured"],
            "case_count": len(cases),
            "document_count": len(docs),
            "custom_abbreviations_count": len(settings.get("custom_abbreviations") or []),
            "pending_review_count": pending_review_count,
        }
    )


async def api_get_settings(_request: Request) -> JSONResponse:
    return JSONResponse(storage.get_public_settings())


async def api_update_settings(request: Request) -> JSONResponse:
    body = await request.json()
    updated = storage.update_settings(body if isinstance(body, dict) else {})
    if updated["local_only"]:
        for task in list(live_sessions):
            if not storage.web_root.get() or live_sessions[task] == request.state.owner:
                task.cancel()
    return JSONResponse(updated)


async def api_test_key(request: Request) -> JSONResponse:
    body = await request.json()
    if storage.get_settings_raw()["local_only"]:
        return local_only_response()
    candidate = str((body or {}).get("gemini_api_key") or "").strip()
    if not candidate or "••••" in candidate:
        candidate = storage.get_settings_raw().get("resolved_api_key", "")
    result = await asyncio.to_thread(gemini_service.test_api_key, candidate)
    return JSONResponse(result)


async def api_list_cases(_request: Request) -> JSONResponse:
    return JSONResponse({"cases": storage.list_cases()})


async def api_restore_cases(request: Request) -> JSONResponse:
    try:
        storage.list_cases()
    except storage.RegisterError:
        body = await request.json()
        try:
            storage.restore_cases(body.get("backup", ""))
        except ValueError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        return JSONResponse({"ok": True})
    return JSONResponse({"ok": False, "error": "The working register is readable."}, status_code=409)


async def api_save_case(request: Request) -> JSONResponse:
    body = await request.json()
    saved = storage.save_case(body if isinstance(body, dict) else {})
    return JSONResponse({"ok": True, "case": saved})


async def api_delete_case(request: Request) -> JSONResponse:
    case_id = request.path_params["case_id"]
    deleted = storage.delete_case(case_id)
    return JSONResponse({"ok": deleted})


async def api_add_case_exhibit(request: Request) -> JSONResponse:
    case_id = request.path_params["case_id"]
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    exhibit_text = str(body.get("exhibit") or "")
    updated_case = storage.add_case_exhibit(case_id, exhibit_text)
    if updated_case is None:
        return JSONResponse({"ok": False, "error": "Case not found."}, status_code=404)
    return JSONResponse({"ok": True, "case": updated_case})


async def api_add_case_file_index(request: Request) -> JSONResponse:
    case_id = request.path_params["case_id"]
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    updated_case = storage.add_case_file_index(case_id, body)
    if updated_case is None:
        return JSONResponse({"ok": False, "error": "Case not found."}, status_code=404)
    return JSONResponse({"ok": True, "case": updated_case})


async def api_add_case_chambers_note(request: Request) -> JSONResponse:
    case_id = request.path_params["case_id"]
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    updated_case = storage.add_case_chambers_note(case_id, body)
    if updated_case is None:
        return JSONResponse({"ok": False, "error": "Case not found."}, status_code=404)
    return JSONResponse({"ok": True, "case": updated_case})


async def api_list_documents(_request: Request) -> JSONResponse:
    return JSONResponse({"documents": storage.list_documents()})


async def api_save_document(request: Request) -> JSONResponse:
    body = await request.json()
    try:
        saved = storage.save_document(body if isinstance(body, dict) else {})
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, 409)
    return JSONResponse({"ok": True, "document": saved})


async def api_delete_document(request: Request) -> JSONResponse:
    doc_id = request.path_params["doc_id"]
    deleted = storage.delete_document(doc_id)
    return JSONResponse({"ok": deleted})


async def api_transcribe_audio(request: Request) -> JSONResponse:
    if storage.get_settings_raw()["local_only"]:
        return local_only_response()
    form = await request.form()
    upload = form.get("audio")
    if upload is None:
        return JSONResponse({"ok": False, "error": "Please choose an audio file first."}, status_code=400)

    mode = str(form.get("mode") or "verbatim")
    diarize = str(form.get("diarize") or "true").lower() in ("true", "1", "yes")
    settings = storage.get_settings_raw()
    language_code = str(form.get("language_code") or settings.get("default_language") or "en-IN")

    filename = getattr(upload, "filename", None) or "recording.wav"
    suffix = Path(filename).suffix or ".wav"
    mime_type = getattr(upload, "content_type", None) or "audio/wav"

    raw_bytes = await upload.read()
    if not raw_bytes:
        return JSONResponse({"ok": False, "error": "The selected audio file is empty."}, status_code=400)

    settings = storage.get_settings_raw()
    if settings["local_only"]:
        return local_only_response()
    api_key = settings.get("resolved_api_key", "")
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp.write(raw_bytes)
            tmp_path = Path(tmp.name)
        result = await asyncio.to_thread(
            gemini_service.transcribe_audio_file,
            api_key,
            tmp_path,
            mime_type,
            mode,
            diarize,
            language_code,
        )
        status = 200 if result.get("ok") else 400
        return JSONResponse(result, status_code=status)
    finally:
        if tmp_path and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


async def api_expand_shorthand(request: Request) -> JSONResponse:
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    text = str(body.get("text") or "")
    custom_abbreviations = storage.get_settings_raw().get("custom_abbreviations", [])
    expanded = legal_formatter.expand_shorthand(text, custom_abbreviations=custom_abbreviations)
    return JSONResponse({"ok": True, "expanded_text": expanded})


async def api_format_transcript(request: Request) -> JSONResponse:
    body: dict[str, Any] = await request.json()
    settings = storage.get_settings_raw()
    api_key = "" if settings["local_only"] else settings.get("resolved_api_key", "")
    custom_abbreviations = settings.get("custom_abbreviations", [])
    language_code = str(body.get("language_code") or settings.get("default_language") or "en-IN")
    translate_to = str(body.get("translate_to") or "")
    result = await asyncio.to_thread(
        gemini_service.proofread_and_format_transcript,
        api_key,
        str(body.get("raw_text") or ""),
        str(body.get("transcript_style") or "proceedings"),
        body.get("meta") if isinstance(body.get("meta"), dict) else {},
        custom_abbreviations,
        language_code,
        translate_to,
        settings["text_model"],
    )
    status = 200 if result.get("ok") else 400
    return JSONResponse(result, status_code=status)


async def api_draft_document(request: Request) -> JSONResponse:
    body: dict[str, Any] = await request.json()
    settings = storage.get_settings_raw()
    api_key = "" if settings["local_only"] else settings.get("resolved_api_key", "")
    custom_abbreviations = settings.get("custom_abbreviations", [])
    language_code = str(body.get("language_code") or settings.get("default_language") or "en-IN")
    translate_to = str(body.get("translate_to") or "")
    result = await asyncio.to_thread(
        gemini_service.draft_judicial_document,
        api_key,
        str(body.get("doc_type") or "ORDER"),
        str(body.get("dictated_text") or ""),
        body.get("meta") if isinstance(body.get("meta"), dict) else {},
        custom_abbreviations,
        language_code,
        translate_to,
        settings["text_model"],
    )
    status = 200 if result.get("ok") else 400
    return JSONResponse(result, status_code=status)


async def api_export_docx(request: Request) -> Response:
    body: dict[str, Any] = await request.json()
    text = str(body.get("content_text") or "").strip()
    if not text:
        return JSONResponse({"ok": False, "error": "There is no text to export yet."}, status_code=400)

    title = str(body.get("title") or "Court_Document")
    case_number = str(body.get("case_number") or "")
    confidential = bool(body.get("confidential", False))

    docx_bytes, out_path = await asyncio.to_thread(
        docx_exporter.create_court_docx_bytes,
        text,
        title,
        case_number,
        confidential,
    )
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={**download_headers(out_path.name),
                 "X-Saved-Path": str(out_path) if str(out_path).isascii() else quote(str(out_path))},
    )


async def api_export_text(request: Request) -> Response:
    try:
        body: dict[str, Any] = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    text = str(body.get("content_text") or "").strip()
    if not text:
        return JSONResponse({"ok": False, "error": "There is no text to export yet."}, status_code=400)

    title = str(body.get("title") or "Court_Document")
    case_number = str(body.get("case_number") or "")
    stem = storage.safe_filename(f"{case_number}_{title}" if case_number else title)
    filename = f"{stem}.txt"
    normalized = "\n".join(line.rstrip() for line in text.splitlines()) + "\n"
    return Response(
        content=normalized.encode("utf-8"),
        media_type="text/plain; charset=utf-8",
        headers=download_headers(filename),
    )


async def ws_live_transcribe(websocket: WebSocket) -> None:
    await websocket.accept()
    params = websocket.query_params
    settings = storage.get_settings_raw()
    mode = params.get("mode", settings.get("default_capture_mode") or "SMART")
    language_code = params.get("lang") or settings.get("default_language") or "en-IN"
    source_text = ""

    # Wait briefly for an optional JSON init frame (carries mode/lang/source_text safely)
    try:
        first_msg = await asyncio.wait_for(websocket.receive(), timeout=2.0)
        if first_msg.get("type") == "websocket.disconnect":
            return
        if first_msg.get("text"):
            import json

            init_data = json.loads(first_msg["text"])
            if init_data.get("type") == "init":
                mode = str(init_data.get("mode") or mode)
                language_code = str(init_data.get("lang") or language_code)
                source_text = str(init_data.get("source_text") or "")
    except asyncio.TimeoutError:
        pass
    except Exception:
        pass

    settings = storage.get_settings_raw()
    if settings["local_only"]:
        await websocket.close(code=1008, reason="Local only is enabled")
        return
    bridge = asyncio.create_task(gemini_service.run_live_transcribe_bridge(
        websocket=websocket,
        api_key=settings.get("resolved_api_key", ""),
        mode=mode,
        language_code=language_code,
        source_text=source_text,
    ))
    live_sessions[bridge] = getattr(websocket.state, "owner", None) or websocket.cookies.get("desk_session")
    try:
        await bridge
    except asyncio.CancelledError:
        await websocket.close(code=1008)
    finally:
        live_sessions.pop(bridge, None)


async def index_page(_request: Request) -> Response:
    index_file = STATIC_DIR / "index.html"
    return Response(index_file.read_text(encoding="utf-8"), media_type="text/html; charset=utf-8")


async def keepalive(request):
    return JSONResponse({"ok": True})


routes = [
    Route("/api/keepalive", keepalive),
    Route("/api/access", protection.access, methods=["GET", "POST"]),
    Route("/api/workspace", workspace.workspace, methods=["GET", "POST"]),
    Route("/api/clips", workspace.clips, methods=["GET", "POST", "DELETE"]),
    Route("/api/revisions", workspace.revisions, methods=["GET", "POST"]),
    Route("/api/test-model", workspace.test_model, methods=["POST"]),
    Route("/", index_page, methods=["GET"]),
    Route("/api/health", api_health, methods=["GET"]),
    Route("/api/settings", api_get_settings, methods=["GET"]),
    Route("/api/settings", api_update_settings, methods=["POST"]),
    Route("/api/settings/test-key", api_test_key, methods=["POST"]),
    Route("/api/cases", api_list_cases, methods=["GET"]),
    Route("/api/cases/restore", api_restore_cases, methods=["POST"]),
    Route("/api/cases", api_save_case, methods=["POST"]),
    Route("/api/cases/{case_id}", api_delete_case, methods=["DELETE"]),
    Route("/api/cases/{case_id}/exhibits", api_add_case_exhibit, methods=["POST"]),
    Route("/api/cases/{case_id}/file-index", api_add_case_file_index, methods=["POST"]),
    Route("/api/cases/{case_id}/chambers-notes", api_add_case_chambers_note, methods=["POST"]),
    Route("/api/documents", api_list_documents, methods=["GET"]),
    Route("/api/documents", api_save_document, methods=["POST"]),
    Route("/api/documents/{doc_id}", api_delete_document, methods=["DELETE"]),
    Route("/api/transcribe-audio", api_transcribe_audio, methods=["POST"]),
    Route("/api/expand-shorthand", api_expand_shorthand, methods=["POST"]),
    Route("/api/format-transcript", api_format_transcript, methods=["POST"]),
    Route("/api/draft-document", api_draft_document, methods=["POST"]),
    Route("/api/export-docx", api_export_docx, methods=["POST"]),
    Route("/api/export-text", api_export_text, methods=["POST"]),
    WebSocketRoute("/ws/live-transcribe", ws_live_transcribe),
    Mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static"),
]

app = Starlette(routes=routes, exception_handlers={storage.RegisterError: register_error, storage.DocumentError: workspace.document_error})
app.add_middleware(protection.AccessGuard)


def run_server(host: str = "127.0.0.1", port: int = 8765) -> None:
    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    run_server()
