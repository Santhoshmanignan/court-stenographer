---
name: court-live-dictation
description: >-
  Use this skill for real-time courtroom recording, live microphone dictation,
  or transcribing court audio/video recordings into speaker-attributed verbatim
  legal records (hearings, witness testimony, arguments, and judge remarks).
---

# Court Live Dictation Skill

Capture spoken testimony, counsel arguments, and judicial remarks into accurate verbatim records using Gemini transcription models or live speech input.

## Modes of Capture

1. **Verbatim Mode (Court Proceedings / Evidence)**:
   - Use for examination-in-chief, cross-examination, re-examination, and oral arguments.
   - Preserve exact spoken wording, self-corrections, objections, and judicial interruptions.
   - Insert standard markers where needed:
     - `[INAUDIBLE]` — speech cannot be reliably heard
     - `[OVERLAPPING SPEECH]` — multiple speakers talking simultaneously
     - `[PAUSED / OFF THE RECORD]` — session pause
     - `[EXHIBIT MARKED: Ex. P-___]` — document tendered during testimony

2. **Smart Dictation Mode (Judge's Chambers / Orders)**:
   - Use when taking dictation from a Judge for orders, notices, or correspondence.
   - Remove filler words ("um", "uh"), apply spoken punctuation, and resolve explicit self-corrections (e.g., "make that 15th December instead") cleanly without altering legal substance.

## Speaker Attribution Tags

Always attribute lines clearly using consistent courtroom labels:
- `THE COURT:` (or `HON'BLE JUDGE:`)
- `COUNSEL FOR PETITIONER / PLAINTIFF / PROSECUTION:`
- `COUNSEL FOR RESPONDENT / DEFENDANT / ACCUSED:`
- `WITNESS (PW-1):` / `WITNESS (DW-1):`
- `COURT MASTER / READER:`

## Technical Integration (Gemini Models)

- **Live Streaming Microphone**: `gemini-3.5-transcribe-live` via Live API (`input_audio_transcription`, 16 kHz mono PCM, `language_codes=["en-IN"]`, `VERBATIM` or `SMART` mode).
- **Recorded Audio Files**: `gemini-3.5-transcribe` via Interactions API with `diarization_mode="speaker"` and Indian legal custom vocabulary.

## Verification Checklist

- [ ] Every spoken turn is attributed to the right speaker or marked `[SPEAKER UNCLEAR]`.
- [ ] Unclear audio is flagged `[INAUDIBLE]` rather than guessed.
- [ ] All statutory sections, exhibit numbers, and dates are double-checked against case metadata.
