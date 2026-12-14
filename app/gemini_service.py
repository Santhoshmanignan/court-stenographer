"""Gemini API integration for live dictation, audio transcription, proofreading, and judicial drafting."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types

from .legal_formatter import (
    LEGAL_VOCABULARY,
    analyze_transcript_offline,
    build_template_offline,
    expand_shorthand,
    extract_review_markers,
    format_transcript_offline,
    normalize_doc_type,
)

TEXT_MODEL = "gemini-3.5-flash-lite"
FAST_MODEL = "gemini-3.5-flash-lite"
TRANSCRIBE_MODEL = "gemini-3.5-transcribe"
LIVE_TRANSCRIBE_MODEL = "gemini-3.5-transcribe-live"

_SUPPORTED_LANGUAGES: dict[str, str] = {
    "en-in": "en-IN",
    "hi-in": "hi-IN",
    "te-in": "te-IN",
    "auto": "auto",
}
_LANGUAGE_LABELS: dict[str, str] = {
    "en-IN": "Indian English",
    "hi-IN": "Hindi (Devanagari script)",
    "te-IN": "Telugu (Telugu script)",
    "auto": "Auto-detect spoken language (English, Hindi, or Telugu)",
}
_TRANSLATE_TARGETS: dict[str, str] = {
    "english": "English",
    "hindi": "Hindi",
    "telugu": "Telugu",
}

BNS_NON_CONVERSION_RULE = (
    "Type whichever criminal code the speaker says (BNS or IPC, BNSS or CrPC, BSA or Evidence Act). "
    "Never convert one to the other yourself."
)


def normalize_language_code(language_code: str | None) -> str:
    cleaned = (language_code or "").strip().lower()
    return _SUPPORTED_LANGUAGES.get(cleaned, "en-IN")


def normalize_translate_to(translate_to: str | None) -> str:
    cleaned = (translate_to or "").strip().lower()
    return _TRANSLATE_TARGETS.get(cleaned, "")


def _language_prompt_block(language_code: str, translate_to: str) -> str:
    lang_label = _LANGUAGE_LABELS.get(language_code, "Indian English")
    lines = [
        f"LANGUAGE RULE: Input language setting is {lang_label} ({language_code}).",
        "Transcribe and draft in the spoken/input language using its native script "
        "(Devanagari script for Hindi, Telugu script for Telugu, English for Indian English), "
        "keeping English legal terms, case numbers, and statutory names in English if spoken in English.",
        "NEVER translate into another language unless explicitly requested below.",
    ]
    if translate_to:
        lines.append(
            f"EXPLICIT TRANSLATION REQUESTED ({translate_to}): Keep the complete court document in its original "
            f"language first, and then append a separate section starting on a new line with the exact heading "
            f"'--- TRANSLATION ({translate_to}) ---' followed by the accurate translation into {translate_to}. "
            "Never replace the original text."
        )
    else:
        lines.append("Do NOT include any translation section.")
    return "\n".join(lines)


def _append_offline_translation_notice(text: str, translate_to: str) -> str:
    if not translate_to or not text:
        return text
    if f"--- TRANSLATION ({translate_to}) ---" in text:
        return text
    return (
        f"{text}\n\n--- TRANSLATION ({translate_to}) ---\n"
        f"[____: Connect Gemini AI in Settings to generate automatic {translate_to} translation]"
    )


def _strip_json_fences(raw: str) -> str:
    cleaned = (raw or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _parse_json_payload(raw_output: str) -> dict[str, Any] | None:
    cleaned = _strip_json_fences(raw_output)
    if not cleaned.startswith("{"):
        return None
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


def _merge_unique_strings(*lists: list[Any]) -> list[str]:
    seen: set[str] = set()
    merged: list[str] = []
    for items in lists:
        for item in items or []:
            val = str(item or "").strip()
            if not val:
                continue
            key = val.lower()
            if key not in seen:
                seen.add(key)
                merged.append(val)
    return merged


def _friendly_error(exc: Exception) -> str:
    msg = str(exc)
    lower = msg.lower()
    if "client has been closed" in lower or "client is closed" in lower:
        return "The app closed its Gemini connection too early. Restart the app and retry."
    if "timeout" in lower or "timed out" in lower or "timeout" in type(exc).__name__.lower():
        return "Gemini did not respond in time. Retry or choose a faster model in Settings."
    if "api_key" in lower or "api key" in lower or "401" in lower or "403" in lower or "permission" in lower:
        return "Your Gemini API key was rejected or expired. Please check it in the Settings tab."
    if "429" in lower or "quota" in lower or "rate" in lower or "resource_exhausted" in lower:
        return "Gemini rate limit reached. Please wait a few seconds and try again."
    if "connect" in lower or "network" in lower or "timeout" in lower or "dns" in lower:
        return "Could not reach Gemini over the internet. Check your internet connection or use Offline Mode."
    return "Gemini service returned an error. Please retry."


def test_api_key(api_key: str) -> dict[str, Any]:
    """Validate a Gemini API key with a minimal request."""
    key = (api_key or "").strip()
    if not key:
        return {"ok": False, "message": "Please paste a Gemini API key first."}
    try:
        client = genai.Client(api_key=key)
        res = client.interactions.create(
            model=FAST_MODEL,
            input="Reply with OK.",
            store=False,
        )
        reply = (res.output_text or "").strip()
        return {
            "ok": True,
            "message": "Gemini accepted the key for the text connection test.",
            "reply": reply,
        }
    except Exception as exc:
        return {"ok": False, "message": _friendly_error(exc)}


def transcribe_audio_file(
    api_key: str,
    file_path: Path,
    mime_type: str = "audio/wav",
    mode: str = "verbatim",
    diarize: bool = True,
    language_code: str = "en-IN",
) -> dict[str, Any]:
    """Transcribe a recorded court audio file using Gemini 3.5 Transcribe."""
    key = (api_key or "").strip()
    if not key:
        return {
            "ok": False,
            "error": "No Gemini API key is saved yet. Open Settings and paste your Gemini API key to transcribe audio recordings.",
        }

    client = genai.Client(api_key=key, http_options={"api_version": "v1beta"})
    uploaded = None
    try:
        uploaded = client.files.upload(
            file=str(file_path),
            config={"mime_type": mime_type or "audio/wav"},
        )

        norm_lang = normalize_language_code(language_code)
        transcription_cfg: dict[str, Any] = {
            "language_codes": [] if norm_lang == "auto" else [norm_lang],
        }
        if diarize:
            # Per Gemini 3.5 Transcribe docs, diarization cannot be combined with custom_vocabulary.
            transcription_cfg["mode"] = {
                "type": "verbatim",
                "diarization_mode": "speaker",
            }
        else:
            transcription_cfg["custom_vocabulary"] = LEGAL_VOCABULARY
            transcription_cfg["mode"] = {
                "type": "smart" if mode.lower() == "smart" else "verbatim"
            }

        res = client.interactions.create(
            model=TRANSCRIBE_MODEL,
            input=[
                {
                    "type": "audio",
                    "uri": uploaded.uri,
                    "mime_type": uploaded.mime_type or mime_type or "audio/wav",
                }
            ],
            generation_config={"transcription_config": transcription_cfg},
            store=False,
        )
        text = (res.output_text or "").strip()
        return {"ok": True, "text": text, "engine": TRANSCRIBE_MODEL}
    except Exception as exc:
        return {"ok": False, "error": _friendly_error(exc)}
    finally:
        if uploaded is not None and getattr(uploaded, "name", None):
            try:
                client.files.delete(name=uploaded.name)
            except Exception:
                pass


def _custom_abbreviations_prompt_section(
    custom_abbreviations: list[dict[str, str]] | None,
) -> str:
    """Format user-defined shorthand entries as prompt context for Gemini."""
    valid = [
        (str(item.get("short") or "").strip(), str(item.get("full") or "").strip())
        for item in (custom_abbreviations or [])
        if isinstance(item, dict)
    ]
    pairs = [(s, f) for s, f in valid if s and f]
    if not pairs:
        return ""
    lines = "\n".join(f"- {s} => {f}" for s, f in pairs)
    return (
        "\n\nUSER'S PERSONAL SHORTHAND DICTIONARY "
        "(expand any remaining occurrences consistently):\n"
        f"{lines}"
    )


def proofread_and_format_transcript(
    api_key: str,
    raw_text: str,
    transcript_style: str = "proceedings",
    meta: dict[str, Any] | None = None,
    custom_abbreviations: list[dict[str, str]] | None = None,
    language_code: str = "en-IN",
    translate_to: str = "",
    text_model: str = TEXT_MODEL,
) -> dict[str, Any]:
    """Proofread, expand shorthand, and format a transcript or proceedings record."""
    meta = meta or {}
    text = (raw_text or "").strip()
    if not text:
        return {"ok": False, "error": "Please enter or dictate some transcript text first."}

    norm_lang = normalize_language_code(language_code)
    norm_translate = normalize_translate_to(translate_to)
    style_norm = (transcript_style or "proceedings").strip().lower()

    def _offline_result(engine_name: str, note: str) -> dict[str, Any]:
        formatted = format_transcript_offline(
            text,
            transcript_style=style_norm,
            meta=meta,
            custom_abbreviations=custom_abbreviations,
        )
        formatted = _append_offline_translation_notice(formatted, norm_translate)
        changes_made, needs_decision = analyze_transcript_offline(
            text,
            formatted,
            transcript_style=style_norm,
            custom_abbreviations=custom_abbreviations,
        )
        return {
            "ok": True,
            "formatted_text": formatted,
            "changes_made": changes_made,
            "needs_decision": needs_decision,
            "engine": engine_name,
            "note": note,
        }

    key = (api_key or "").strip()
    if style_norm != "proofread":
        original = _offline_result("offline-formatter", "Verbatim record formatted locally.")
        if not (key and norm_translate):
            return original
        # Generate only the requested translation. Keep the original record immutable.
        record = format_transcript_offline(text, style_norm, meta)
        try:
            with genai.Client(api_key=key) as client:
                response = client.interactions.create(
                    model=text_model,
                    system_instruction=f"Translate the supplied court record into {norm_translate}. "
                    "Return only the translation. Preserve names, statute references and uncertainty markers.",
                    input=record,
                    store=False,
                )
            translation = (response.output_text or "").strip()
            if translation:
                original["formatted_text"] = f"{record}\n\n--- TRANSLATION ({norm_translate}) ---\n{translation}"
                original["needs_decision"] = extract_review_markers(original["formatted_text"])
                original["note"] = "Original formatted locally. Translation generated by Gemini."
        except Exception as exc:
            original["note"] = "Original preserved. Translation unavailable. " + _friendly_error(exc)
        return original
    if not key:
        return _offline_result(
            "offline-formatter",
            "Formatted locally using built-in Indian court rules.",
        )

    pre_expanded = expand_shorthand(text, custom_abbreviations=custom_abbreviations)
    style_label = "Proofread an existing court transcript or draft without altering meaning."

    system_prompt = (
        "You are a personal stenographer to an Hon'ble Judge in India. "
        "Your job is to prepare or proofread verbatim Indian court proceedings, witness depositions, or existing drafts.\n\n"
        "CRITICAL RULES:\n"
        "1. NEVER invent testimony, facts, dates, case numbers, names, amounts, or statutory sections.\n"
        f"2. STRICT BNS/BNSS/BSA RULE: {BNS_NON_CONVERSION_RULE}\n"
        "3. For Record of Proceedings (Job 1), use exact labels: `JUDGE:`, `COUNSEL FOR PETITIONER:`, "
        "`COUNSEL FOR RESPONDENT:`, `WITNESS:`, `PUBLIC PROSECUTOR:`, `COURT MASTER:`, `Q:`, `A:`, "
        "exact notations: `[inaudible]`, `[unclear: word?]`, `[crosstalk]`, `[pause]`, `[witness sworn in]`, "
        "`[exhibit marked: Ex. P-1]`, `[document handed up]`, `[sic]`, `[confirm]`, and end with `-- End of record --`.\n"
        "4. For Proofread & Check Only (Job 3), fix spelling, grammar, punctuation, homophone errors, and legal formatting "
        "without altering the Judge's or witness's intended meaning, and flag uncertain names/numbers with `[confirm]` or `[sic]`.\n"
        "5. For missing mandatory details, mark `[____]` or `[____: detail]`.\n"
        f"6. {_language_prompt_block(norm_lang, norm_translate)}\n"
        "7. Return ONLY valid JSON with keys:\n"
        '   {"formatted_text": "...", "changes_made": ["..."], "needs_decision": ["..."]}\n'
        "   where `changes_made` is a short list of fixes made and `needs_decision` lists names, numbers, or unclear items needing the Judge's decision."
        f"{_custom_abbreviations_prompt_section(custom_abbreviations)}"
    )
    user_prompt = (
        f"Mode: {style_label}\n"
        f"Court Name: {meta.get('court_name') or '[____: COURT NAME]'}\n"
        f"Case Number: {meta.get('case_number') or '[____: CASE NO.]'}\n"
        f"Presiding Officer / Judge: {meta.get('judge_name') or '[____: PRESIDING OFFICER]'}\n"
        f"Petitioner / Plaintiff: {meta.get('petitioner') or '[____: PETITIONER]'}\n"
        f"Respondent / Defendant: {meta.get('respondent') or '[____: RESPONDENT]'}\n"
        f"Date of Hearing: {meta.get('hearing_date') or '[____: Hearing date]'}\n"
        f"Confidential: {'YES - include [CONFIDENTIAL / IN-CAMERA PROCEEDING] at top' if meta.get('confidential') else 'No'}\n\n"
        f"RAW DICTATION / TEXT TO PREPARE:\n{pre_expanded}"
    )

    try:
        client = genai.Client(api_key=key)
        res = client.interactions.create(
            model=text_model,
            system_instruction=system_prompt,
            input=user_prompt,
            store=False,
        )
        raw_output = (res.output_text or "").strip()
        parsed = _parse_json_payload(raw_output)
        if parsed is not None:
            formatted = str(parsed.get("formatted_text") or "").strip()
            changes_made = _merge_unique_strings(parsed.get("changes_made") or [])
            needs_decision = _merge_unique_strings(
                parsed.get("needs_decision") or [],
                extract_review_markers(formatted),
            )
        else:
            formatted = raw_output
            changes_made, needs_decision = analyze_transcript_offline(
                text,
                formatted,
                transcript_style=style_norm,
                custom_abbreviations=custom_abbreviations,
            )

        if not formatted:
            return _offline_result(
                "offline-fallback",
                "Used built-in formatter fallback for empty model output.",
            )

        return {
            "ok": True,
            "formatted_text": formatted,
            "changes_made": changes_made,
            "needs_decision": needs_decision,
            "engine": text_model,
        }
    except Exception as exc:
        # Graceful offline fallback so the Judge is never stuck mid-session
        return _offline_result(
            "offline-fallback",
            f"{_friendly_error(exc)} Used built-in offline formatter instead.",
        )


def draft_judicial_document(
    api_key: str,
    doc_type: str,
    dictated_text: str,
    meta: dict[str, Any] | None = None,
    custom_abbreviations: list[dict[str, str]] | None = None,
    language_code: str = "en-IN",
    translate_to: str = "",
    text_model: str = TEXT_MODEL,
) -> dict[str, Any]:
    """Draft a formal Indian court ORDER, INTERIM ORDER, JUDGMENT, NOTICE, or LETTER from Judge dictation."""
    meta = meta or {}
    text = (dictated_text or "").strip()
    if not text:
        return {"ok": False, "error": "Please dictate or type the Judge's points first."}

    norm_lang = normalize_language_code(language_code)
    norm_translate = normalize_translate_to(translate_to)
    canonical_type = normalize_doc_type(doc_type)

    def _offline_draft(engine_name: str, note: str) -> dict[str, Any]:
        drafted = build_template_offline(
            canonical_type,
            text,
            meta=meta,
            custom_abbreviations=custom_abbreviations,
        )
        drafted = _append_offline_translation_notice(drafted, norm_translate)
        return {
            "ok": True,
            "draft_text": drafted,
            "please_confirm": extract_review_markers(drafted),
            "engine": engine_name,
            "note": note,
        }

    key = (api_key or "").strip()
    if not key:
        return _offline_draft(
            "offline-template",
            "Drafted locally using the built-in Indian court template.",
        )

    pre_expanded = expand_shorthand(text, custom_abbreviations=custom_abbreviations)
    system_prompt = (
        "You are a personal stenographer to an Hon'ble Judge in India. "
        "Take the Judge's spoken dictation or dictated points and prepare a formal, dignified, court-ready "
        f"Indian court {canonical_type} (supported types: ORDER, INTERIM ORDER, JUDGMENT, NOTICE, LETTER).\n\n"
        "STRICT RULES:\n"
        "1. NEVER fabricate case facts, legal precedents, statutory citations, dates, amounts, or judicial reasoning that were not dictated.\n"
        f"2. STRICT BNS/BNSS/BSA RULE: {BNS_NON_CONVERSION_RULE}\n"
        "3. Exact top-to-bottom layout:\n"
        "   - Optional `[CONFIDENTIAL / IN-CAMERA PROCEEDING]` if confidential\n"
        "   - `IN THE COURT OF ...` (ALL CAPITALS)\n"
        "   - Case Number\n"
        "   - Parties: `<Petitioner / Plaintiff> ... Petitioner / Plaintiff`, `versus`, `<Respondent / Defendant> ... Respondent / Defendant`\n"
        f"   - Title in ALL CAPITALS (`{canonical_type}`)\n"
        "   - `Dated: <date>`\n"
        "   - Numbered paragraphs (`1.`, `2.`, ...) expanding shorthand into formal judicial register while staying 100% faithful to the Judge's dictation\n"
        "   - **Operative direction in its own numbered paragraph**\n"
        "   - Signature block: `Sd/-` followed by the Judge's name and designation\n"
        "   - Use only confirmed closing wording. Never assume pronouncement, sealing or service. "
        "For a letter, use Yours faithfully before the signature. Flag any missing procedural details.\n"
        "4. Mark any missing or unclear details with `[____]` or `[____: detail]` (or `[sic]` / `[confirm]`).\n"
        f"5. {_language_prompt_block(norm_lang, norm_translate)}\n"
        "6. Return ONLY valid JSON with keys:\n"
        '   {"draft_text": "...", "please_confirm": ["..."]}\n'
        "   where `please_confirm` lists every `[____...]` / `[sic]` / `[confirm]` item for the Judge to check before signing."
        f"{_custom_abbreviations_prompt_section(custom_abbreviations)}"
    )
    user_prompt = (
        f"Preferred heading: {meta.get('heading', '')}\n"
        f"Approved closing: {meta.get('closing_line', '')}\n"
        f"Writing preferences (style only): {meta.get('style', '')}\n"
        f"Document Type: {canonical_type}\n"
        f"Court Name: {meta.get('court_name') or '[____: COURT NAME]'}\n"
        f"Court Level: {meta.get('court_level') or 'District & Sessions Court'}\n"
        f"Case Number: {meta.get('case_number') or '[____: CASE NO.]'}\n"
        f"Presiding Officer / Judge: {meta.get('judge_name') or '[____: Hon\'ble Judge Name]'}\n"
        f"Judge Designation: {meta.get('judge_designation') or '[____: Judge Designation]'}\n"
        f"Petitioner / Plaintiff: {meta.get('petitioner') or '[____: PETITIONER / PLAINTIFF]'}\n"
        f"Respondent / Defendant: {meta.get('respondent') or '[____: RESPONDENT / DEFENDANT]'}\n"
        f"Date: {meta.get('hearing_date') or '[____: Hearing date]'}\n"
        f"Confidential: {'YES - mark [CONFIDENTIAL / IN-CAMERA PROCEEDING]' if meta.get('confidential') else 'No'}\n\n"
        f"JUDGE'S DICTATION / POINTS:\n{pre_expanded}"
    )

    try:
        client = genai.Client(api_key=key)
        res = client.interactions.create(
            model=text_model,
            system_instruction=system_prompt,
            input=user_prompt,
            store=False,
        )
        raw_output = (res.output_text or "").strip()
        parsed = _parse_json_payload(raw_output)
        if parsed is not None:
            drafted = str(parsed.get("draft_text") or "").strip()
            please_confirm = _merge_unique_strings(
                parsed.get("please_confirm") or [],
                extract_review_markers(drafted),
            )
        else:
            drafted = raw_output
            please_confirm = extract_review_markers(drafted)

        if not drafted:
            return _offline_draft(
                "offline-fallback",
                "Used built-in template fallback for empty model output.",
            )

        if not str(meta.get("hearing_date") or "").strip():
            marker = "[____: Hearing date]"
            if re.search(r"(?im)^Dated:.*$", drafted):
                drafted = re.sub(r"(?im)^Dated:.*$", f"Dated: {marker}", drafted, count=1)
            else:
                drafted = f"Dated: {marker}\n{drafted}"
            please_confirm = _merge_unique_strings(please_confirm, [marker])

        return {
            "ok": True,
            "draft_text": drafted,
            "please_confirm": please_confirm,
            "engine": text_model,
        }
    except Exception as exc:
        return _offline_draft(
            "offline-fallback",
            f"{_friendly_error(exc)} Used built-in court template instead.",
        )


async def run_live_transcribe_bridge(
    websocket: Any,
    api_key: str,
    mode: str = "VERBATIM",
    language_code: str = "en-IN",
    source_text: str = "",
) -> None:
    """Bridge browser WebSocket 16kHz PCM audio to Gemini 3.5 Transcribe Live API."""
    key = (api_key or "").strip()
    if not key:
        await websocket.send_json(
            {
                "type": "error",
                "message": "No Gemini API key is saved yet. Open Settings to paste your key, or use Browser Voice Mode.",
            }
        )
        return

    norm_mode = "SMART" if str(mode).upper() == "SMART" else "VERBATIM"
    norm_lang = normalize_language_code(language_code)
    transcription_kwargs: dict[str, Any] = {
        "language_codes": [] if norm_lang == "auto" else [norm_lang],
        "mode": norm_mode,
        "custom_vocabulary": LEGAL_VOCABULARY,
    }
    if norm_mode == "SMART" and source_text.strip():
        # Live API caps source_text at 64 KiB
        transcription_kwargs["source_text"] = source_text.strip()[:60000]

    stop_event = asyncio.Event()
    draining = asyncio.Event()
    final_turn = asyncio.Event()

    try:
        config = types.LiveConnectConfig(
            response_modalities=["TEXT"],
            input_audio_transcription=types.AudioTranscriptionConfig(**transcription_kwargs),
        )

        client = genai.Client(api_key=key, http_options={"api_version": "v1beta"})
        async with client.aio.live.connect(model=LIVE_TRANSCRIBE_MODEL, config=config) as session:
            await websocket.send_json(
                {
                    "type": "ready",
                    "mode": norm_mode,
                    "model": LIVE_TRANSCRIBE_MODEL,
                }
            )

            async def _forward_client_audio() -> None:
                try:
                    while not stop_event.is_set():
                        message = await websocket.receive()
                        msg_type = message.get("type")
                        if msg_type == "websocket.disconnect":
                            stop_event.set()
                            break
                        raw_bytes = message.get("bytes")
                        if raw_bytes:
                            await session.send_realtime_input(
                                audio=types.Blob(data=raw_bytes, mime_type="audio/pcm;rate=16000")
                            )
                            continue
                        raw_text = message.get("text")
                        if raw_text:
                            try:
                                payload = json.loads(raw_text)
                            except json.JSONDecodeError:
                                continue
                            action = payload.get("type")
                            if action == "audio_stream_end":
                                await session.send_realtime_input(audio_stream_end=True)
                            elif action == "stop":
                                draining.set()
                                await session.send_realtime_input(audio_stream_end=True)
                                # Some sessions emit transcription without a turn-complete event.
                                try:
                                    await asyncio.wait_for(final_turn.wait(), timeout=8)
                                except asyncio.TimeoutError:
                                    pass
                                break
                except Exception as exc:
                    await websocket.send_json({"type": "error", "message": _friendly_error(exc)})
                    stop_event.set()

            async def _forward_gemini_transcripts() -> None:
                try:
                    # AsyncSession.receive() exits at each turn_complete; loop across turns until stopped.
                    while not stop_event.is_set():
                        received_any = False
                        final_during_drain = False
                        async for response in session.receive():
                            received_any = True
                            if stop_event.is_set():
                                break
                            sc = getattr(response, "server_content", None)
                            if not sc:
                                continue
                            interim = getattr(sc, "interim_input_transcription", None)
                            if interim and getattr(interim, "text", None) is not None:
                                await websocket.send_json(
                                    {
                                        "type": "interim",
                                        "mode": norm_mode,
                                        "text": interim.text or "",
                                    }
                                )
                            final_tr = getattr(sc, "input_transcription", None)
                            if final_tr and getattr(final_tr, "text", None) is not None:
                                if draining.is_set() and final_tr.text:
                                    final_during_drain = True
                                await websocket.send_json(
                                    {
                                        "type": "final",
                                        "mode": norm_mode,
                                        "text": final_tr.text or "",
                                    }
                                )
                            if final_during_drain and getattr(sc, "turn_complete", False):
                                final_turn.set()
                        if not received_any:
                            break
                except Exception as exc:
                    if not stop_event.is_set():
                        try:
                            await websocket.send_json(
                                {"type": "error", "message": _friendly_error(exc)}
                            )
                        except Exception:
                            pass
                    stop_event.set()

            sender_task = asyncio.create_task(_forward_client_audio())
            receiver_task = asyncio.create_task(_forward_gemini_transcripts())
            tasks = (sender_task, receiver_task)
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                if draining.is_set() and not stop_event.is_set():
                    await websocket.send_json({"type": "done"})
                elif not stop_event.is_set():
                    await websocket.send_json({"type": "error", "message": "Live transcription ended unexpectedly."})
            finally:
                stop_event.set()
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
    except Exception as exc:
        try:
            await websocket.send_json({"type": "error", "message": _friendly_error(exc)})
        except Exception:
            pass
