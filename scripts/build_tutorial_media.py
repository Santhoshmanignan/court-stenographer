"""Build onboarding PowerPoint deck (Court_Stenographer_Guide.pptx) and narrated 1080p walkthrough video (Court_Stenographer_Walkthrough.mp4)."""

from __future__ import annotations

import asyncio
import math
import shutil
import subprocess
import tempfile
import textwrap
import wave
from dataclasses import dataclass
from pathlib import Path

import edge_tts
import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

BASE_DIR = Path(__file__).resolve().parent.parent
SHOTS_DIR = BASE_DIR / "docs" / "guide_shots"
PPTX_OUT = BASE_DIR / "Court_Stenographer_Guide.pptx"
VIDEO_OUT = BASE_DIR / "Court_Stenographer_Walkthrough.mp4"

# Indian Judicial Chambers palette
HEX_PARCHMENT = (245, 241, 232)   # #F5F1E8
HEX_IVORY = (255, 253, 248)       # #FFFDF8
HEX_NAVY = (22, 34, 53)           # #162235
HEX_OXBLOOD = (122, 32, 43)       # #7A202B
HEX_BRASS = (162, 125, 59)        # #A27D3B
HEX_BORDER = (213, 203, 184)      # #D5CBB8
HEX_TEXT = (31, 41, 55)           # #1F2937
HEX_MUTED = (75, 85, 99)          # #4B5563
HEX_SLATE_CARD = (248, 244, 235)  # #F8F4EB

C_PARCHMENT = RGBColor(*HEX_PARCHMENT)
C_IVORY = RGBColor(*HEX_IVORY)
C_NAVY = RGBColor(*HEX_NAVY)
C_OXBLOOD = RGBColor(*HEX_OXBLOOD)
C_BRASS = RGBColor(*HEX_BRASS)
C_BORDER = RGBColor(*HEX_BORDER)
C_TEXT = RGBColor(*HEX_TEXT)
C_MUTED = RGBColor(*HEX_MUTED)
C_SLATE_CARD = RGBColor(*HEX_SLATE_CARD)

FONT_SERIF = "Georgia"
FONT_SANS = "Segoe UI"
TTS_VOICE = "en-IN-NeerjaNeural"
TTS_RATE = "-6%"

VIDEO_W = 1920
VIDEO_H = 1080
FPS = 30


@dataclass(frozen=True)
class SceneBeat:
    narration: str
    subtitle: str
    spotlight: tuple[float, float, float, float] | None  # normalized (x0, y0, x1, y1) on 1440x960
    zoom: tuple[float, float] = (1.0, 1.03)
    focus: tuple[float, float] = (0.5, 0.5)


@dataclass(frozen=True)
class VideoScene:
    step_label: str
    title: str
    screenshot: str
    beats: tuple[SceneBeat, ...]


VIDEO_SCENES: tuple[VideoScene, ...] = (
    VideoScene(
        step_label="Step 1 of 8",
        title="Welcome to Court Stenographer Desk",
        screenshot="01_judge_dictation_input.png",
        beats=(
            SceneBeat(
                narration="Welcome to Court Stenographer Desk, built for the Hon'ble Judge.",
                subtitle="Welcome to Court Stenographer Desk — personal assistant for the Hon'ble Judge.",
                spotlight=(0.01, 0.0, 0.99, 0.22),
                zoom=(1.0, 1.03),
                focus=(0.5, 0.14),
            ),
            SceneBeat(
                narration="Dictate orders, record proceedings, proofread drafts, and export ready files.",
                subtitle="Dictate Orders, record Proceedings, proofread drafts, and export Word or Text.",
                spotlight=(0.02, 0.16, 0.98, 0.22),
                zoom=(1.02, 1.04),
                focus=(0.5, 0.35),
            ),
        ),
    ),
    VideoScene(
        step_label="Step 2 of 8",
        title="One-Time Setup & Personal Shorthand",
        screenshot="06_settings_guide.png",
        beats=(
            SceneBeat(
                narration="Open Settings to paste your Gemini key once for AI.",
                subtitle="Paste your Gemini key once in Settings — or use Free Browser Voice offline.",
                spotlight=(0.03, 0.08, 0.49, 0.56),
                zoom=(1.01, 1.05),
                focus=(0.26, 0.34),
            ),
            SceneBeat(
                narration="Save your Judge designation for S-d slash blocks and personal shorthand.",
                subtitle="Save Judge Name & Designation for Sd/- blocks and your Personal Shorthand.",
                spotlight=(0.50, 0.08, 0.96, 0.46),
                zoom=(1.02, 1.06),
                focus=(0.68, 0.45),
            ),
        ),
    ),
    VideoScene(
        step_label="Step 3 of 8",
        title="Tab 1: Judge's Dictation & Languages",
        screenshot="01_judge_dictation_input.png",
        beats=(
            SceneBeat(
                narration="Tab one is Judge's Dictation. Pick your case and spoken language.",
                subtitle="Tab 1 opens to Judge's Dictation. Pick your active case and spoken language.",
                spotlight=(0.04, 0.24, 0.95, 0.41),
                zoom=(1.01, 1.05),
                focus=(0.5, 0.30),
            ),
            SceneBeat(
                narration="Click Start Microphone, choose Order or Judgment, and Prepare Finished Paper.",
                subtitle="Click START MICROPHONE, choose ORDER / JUDGMENT, then Prepare Finished Paper.",
                spotlight=(0.04, 0.42, 0.49, 0.99),
                zoom=(1.02, 1.06),
                focus=(0.27, 0.70),
            ),
        ),
    ),
    VideoScene(
        step_label="Step 4 of 8",
        title="Finished Court Paper, Sd/- & Please Confirm",
        screenshot="02_judge_finished_paper.png",
        beats=(
            SceneBeat(
                narration="Step B builds the formal layout with versus and S-d slash.",
                subtitle="Step B formats caption, versus, numbered paragraphs, Sd/-, and closing line.",
                spotlight=(0.50, 0.16, 0.95, 0.79),
                zoom=(1.01, 1.05),
                focus=(0.73, 0.48),
            ),
            SceneBeat(
                narration="Verify Please Confirm items, then download Word, text, or PDF.",
                subtitle="Review missing [____] items in Please Confirm, then export Word, Text, or PDF.",
                spotlight=(0.50, 0.79, 0.95, 0.99),
                zoom=(1.03, 1.07),
                focus=(0.73, 0.86),
            ),
        ),
    ),
    VideoScene(
        step_label="Step 5 of 8",
        title="Tab 2: Record of Proceedings",
        screenshot="03_record_proceedings.png",
        beats=(
            SceneBeat(
                narration="Tab two records hearings verbatim with speaker labels and timestamps.",
                subtitle="Tab 2 records hearings verbatim. Tap speaker labels (JUDGE:, Q:, A:) or timestamps.",
                spotlight=(0.04, 0.24, 0.95, 0.43),
                zoom=(1.01, 1.05),
                focus=(0.50, 0.33),
            ),
            SceneBeat(
                narration="Insert End of record, log exhibits, or play Read Aloud.",
                subtitle="Insert -- End of record --, Log Exhibit to Case, or proofread with Read Aloud.",
                spotlight=(0.04, 0.44, 0.95, 0.99),
                zoom=(1.02, 1.05),
                focus=(0.50, 0.70),
            ),
        ),
    ),
    VideoScene(
        step_label="Step 6 of 8",
        title="Tab 3: Proofread & Check Decisions",
        screenshot="04_proofread_format.png",
        beats=(
            SceneBeat(
                narration="Tab three proofreads drafts without inventing facts or converting BNS codes.",
                subtitle="Tab 3 proofreads drafts — never inventing facts or converting BNS / IPC codes.",
                spotlight=(0.04, 0.08, 0.49, 0.76),
                zoom=(1.01, 1.05),
                focus=(0.27, 0.42),
            ),
            SceneBeat(
                narration="Check Changes Made and Needs Your Decision before saving.",
                subtitle="Review Changes Made and Needs Your Decision before saving or exporting.",
                spotlight=(0.50, 0.50, 0.95, 0.98),
                zoom=(1.02, 1.06),
                focus=(0.73, 0.72),
            ),
        ),
    ),
    VideoScene(
        step_label="Step 7 of 8",
        title="Tab 4: Case Files, File Index & Cause List",
        screenshot="05_case_files_cause_list.png",
        beats=(
            SceneBeat(
                narration="Tab four organizes your cause list, exhibits, index, and chambers notes.",
                subtitle="Tab 4 keeps Cause List, hearing times, Exhibits, File Index, and Chambers Notes.",
                spotlight=(0.04, 0.24, 0.49, 0.92),
                zoom=(1.01, 1.05),
                focus=(0.27, 0.56),
            ),
            SceneBeat(
                narration="Search or filter cases and reopen saved records anytime.",
                subtitle="Search or filter cases and saved records, and reopen any document in one click.",
                spotlight=(0.50, 0.24, 0.95, 0.79),
                zoom=(1.02, 1.06),
                focus=(0.73, 0.52),
            ),
        ),
    ),
    VideoScene(
        step_label="Step 8 of 8",
        title="Built-in Helpers & 3-Step Daily Checklist",
        screenshot="02_judge_finished_paper.png",
        beats=(
            SceneBeat(
                narration="Built-in helpers expand shorthand, undo edits, and replay audio.",
                subtitle="Helpers: Expand Shorthand, Undo, Find & Replace, and 0.75x / 1x / 1.25x audio.",
                spotlight=(0.04, 0.74, 0.49, 0.99),
                zoom=(1.01, 1.04),
                focus=(0.27, 0.85),
            ),
            SceneBeat(
                narration="Select your case, dictate calmly, check Please Confirm, and export.",
                subtitle="Daily 3 Steps: 1. Choose Case  ·  2. Dictate or Proofread  ·  3. Verify & Export.",
                spotlight=(0.50, 0.48, 0.95, 0.99),
                zoom=(1.02, 1.05),
                focus=(0.72, 0.74),
            ),
        ),
    ),
)


def _find_font(candidates: list[str], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    fonts_dir = Path("C:/Windows/Fonts")
    for name in candidates:
        candidate = fonts_dir / name
        if candidate.exists():
            return ImageFont.truetype(str(candidate), size=size)
    return ImageFont.load_default()


# ---------------------------------------------------------------------------
# Part A: PowerPoint Deck (16:9 widescreen, 9 slides)
# ---------------------------------------------------------------------------

def _set_slide_bg(slide, color: RGBColor = C_PARCHMENT) -> None:
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = color


def _add_rect(slide, left: float, top: float, width: float, height: float, fill_color: RGBColor, line_color: RGBColor | None = None, line_pt: float = 1.0):
    shape = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(height)
    )
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill_color
    if line_color is not None:
        shape.line.color.rgb = line_color
        shape.line.width = Pt(line_pt)
    else:
        shape.line.fill.background()
    return shape


def _add_textbox(
    slide,
    left: float,
    top: float,
    width: float,
    height: float,
    text: str = "",
    *,
    font_name: str = FONT_SANS,
    font_size: int = 14,
    color: RGBColor = C_TEXT,
    bold: bool = False,
    italic: bool = False,
    align: PP_ALIGN = PP_ALIGN.LEFT,
):
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = Inches(0.04)
    tf.margin_right = Inches(0.04)
    tf.margin_top = Inches(0.02)
    tf.margin_bottom = Inches(0.02)
    if text:
        p = tf.paragraphs[0]
        p.alignment = align
        run = p.add_run()
        run.text = text
        run.font.name = font_name
        run.font.size = Pt(font_size)
        run.font.color.rgb = color
        run.font.bold = bold
        run.font.italic = italic
    return box


def _add_header_and_footer(slide, eyebrow: str, title: str, slide_num: int, total_slides: int = 9) -> None:
    _set_slide_bg(slide, C_PARCHMENT)
    # Navy top band
    _add_rect(slide, 0.0, 0.0, 13.333, 1.08, C_NAVY)
    _add_rect(slide, 0.0, 1.08, 13.333, 0.045, C_BRASS)

    _add_textbox(
        slide,
        0.55,
        0.13,
        10.5,
        0.26,
        eyebrow.upper(),
        font_name=FONT_SANS,
        font_size=10,
        color=C_BRASS,
        bold=True,
    )
    _add_textbox(
        slide,
        0.55,
        0.38,
        11.2,
        0.58,
        title,
        font_name=FONT_SERIF,
        font_size=24,
        color=C_IVORY,
        bold=True,
    )

    # Slide pill badge on top right
    badge = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, Inches(11.45), Inches(0.32), Inches(1.35), Inches(0.42)
    )
    badge.fill.solid()
    badge.fill.fore_color.rgb = C_OXBLOOD
    badge.line.color.rgb = C_BRASS
    badge.line.width = Pt(1.2)
    tf = badge.text_frame
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    r = p.add_run()
    r.text = f"{slide_num} / {total_slides}"
    r.font.name = FONT_SANS
    r.font.size = Pt(12)
    r.font.bold = True
    r.font.color.rgb = C_IVORY

    # Subtle bottom footer rule
    _add_rect(slide, 0.55, 7.12, 12.233, 0.015, C_BORDER)
    _add_textbox(
        slide,
        0.55,
        7.16,
        9.0,
        0.26,
        "Court Stenographer Desk  ·  Personal Stenographer Workflow for the Hon'ble Judge",
        font_name=FONT_SANS,
        font_size=10,
        color=C_MUTED,
    )
    _add_textbox(
        slide,
        10.5,
        7.16,
        2.28,
        0.26,
        f"Slide {slide_num} of {total_slides}",
        font_name=FONT_SANS,
        font_size=10,
        color=C_MUTED,
        align=PP_ALIGN.RIGHT,
    )


def _add_framed_screenshot(slide, image_name: str, left: float, top: float, width: float) -> None:
    # 1440x960 has exact 3:2 ratio -> height = width * 2 / 3
    img_h = width * (960.0 / 1440.0)
    pad = 0.07
    _add_rect(
        slide,
        left - pad,
        top - pad,
        width + 2 * pad,
        img_h + 2 * pad,
        C_IVORY,
        line_color=C_BORDER,
        line_pt=1.25,
    )
    _add_rect(slide, left - pad, top - pad, width + 2 * pad, 0.04, C_OXBLOOD)
    slide.shapes.add_picture(
        str(SHOTS_DIR / image_name),
        Inches(left),
        Inches(top),
        width=Inches(width),
    )


def _add_callout_cards(
    slide,
    left: float,
    top: float,
    width: float,
    steps: list[tuple[str, str]],
    note_title: str = "",
    note_body: str = "",
) -> None:
    card_h = 1.04
    gap = 0.11
    cur_top = top
    for idx, (heading, detail) in enumerate(steps, start=1):
        _add_rect(slide, left, cur_top, width, card_h, C_IVORY, line_color=C_BORDER, line_pt=1.0)
        _add_rect(slide, left, cur_top, 0.06, card_h, C_OXBLOOD if idx % 2 else C_NAVY)

        # Number badge
        num_box = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE,
            Inches(left + 0.15),
            Inches(cur_top + 0.14),
            Inches(0.36),
            Inches(0.34),
        )
        num_box.fill.solid()
        num_box.fill.fore_color.rgb = C_NAVY
        num_box.line.fill.background()
        tf = num_box.text_frame
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = str(idx)
        r.font.name = FONT_SANS
        r.font.size = Pt(12)
        r.font.bold = True
        r.font.color.rgb = C_IVORY

        tb = slide.shapes.add_textbox(
            Inches(left + 0.60),
            Inches(cur_top + 0.10),
            Inches(width - 0.72),
            Inches(card_h - 0.16),
        )
        tf2 = tb.text_frame
        tf2.word_wrap = True
        tf2.margin_left = tf2.margin_right = tf2.margin_top = tf2.margin_bottom = 0
        p1 = tf2.paragraphs[0]
        r1 = p1.add_run()
        r1.text = heading
        r1.font.name = FONT_SERIF
        r1.font.size = Pt(13)
        r1.font.bold = True
        r1.font.color.rgb = C_NAVY

        p2 = tf2.add_paragraph()
        p2.space_before = Pt(3)
        r2 = p2.add_run()
        r2.text = detail
        r2.font.name = FONT_SANS
        r2.font.size = Pt(11.5)
        r2.font.color.rgb = C_TEXT

        cur_top += card_h + gap

    if note_title and note_body and cur_top + 0.85 <= 7.05:
        rem_h = min(1.02, 7.02 - cur_top)
        _add_rect(slide, left, cur_top, width, rem_h, C_SLATE_CARD, line_color=C_BRASS, line_pt=1.1)
        tb = slide.shapes.add_textbox(
            Inches(left + 0.14),
            Inches(cur_top + 0.08),
            Inches(width - 0.28),
            Inches(rem_h - 0.14),
        )
        tf = tb.text_frame
        tf.word_wrap = True
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        p1 = tf.paragraphs[0]
        r1 = p1.add_run()
        r1.text = note_title
        r1.font.name = FONT_SANS
        r1.font.size = Pt(11.5)
        r1.font.bold = True
        r1.font.color.rgb = C_OXBLOOD
        p2 = tf.add_paragraph()
        p2.space_before = Pt(2)
        r2 = p2.add_run()
        r2.text = note_body
        r2.font.name = FONT_SANS
        r2.font.size = Pt(11)
        r2.font.color.rgb = C_TEXT


def build_pptx() -> Path:
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank_layout = prs.slide_layouts[6]

    # Slide 1: Welcome & 3-Step Overview
    s1 = prs.slides.add_slide(blank_layout)
    _set_slide_bg(s1, C_PARCHMENT)
    _add_rect(s1, 0.0, 0.0, 13.333, 1.95, C_NAVY)
    _add_rect(s1, 0.0, 1.95, 13.333, 0.06, C_BRASS)
    _add_textbox(
        s1, 0.65, 0.28, 11.5, 0.28,
        "CHAMBERS WORKSTATION  ·  INDIAN COURTS USER GUIDE",
        font_name=FONT_SANS, font_size=11, color=C_BRASS, bold=True,
    )
    _add_textbox(
        s1, 0.65, 0.62, 11.8, 0.65,
        "Court Stenographer Desk",
        font_name=FONT_SERIF, font_size=34, color=C_IVORY, bold=True,
    )
    _add_textbox(
        s1, 0.65, 1.30, 11.8, 0.45,
        "Personal Stenographer for the Hon'ble Judge — dictation, formal orders, proceedings & chambers records",
        font_name=FONT_SANS, font_size=15, color=C_PARCHMENT,
    )

    _add_framed_screenshot(s1, "01_judge_dictation_input.png", left=5.95, top=2.35, width=6.72)

    overview_cards = [
        ("1. Speak or Paste Notes", "Dictate Orders, Judgments, Notices, Letters, or Proceedings in English, Hindi, or Telugu."),
        ("2. Review Please Confirm", "Every missing blank appears clearly as [____] and in a checklist before signing."),
        ("3. Export Ready to Sign", "Download formatted Word (.docx), Plain Text (.txt), or print-ready PDF privately on your PC."),
    ]
    _add_callout_cards(
        s1,
        left=0.65,
        top=2.35,
        width=4.95,
        steps=overview_cards,
        note_title="Private & Offline-Ready",
        note_body="All cases, documents, and exports stay locally inside your computer's data/ folder.",
    )
    _add_rect(s1, 0.65, 7.12, 12.033, 0.015, C_BORDER)
    _add_textbox(
        s1, 0.65, 7.16, 12.0, 0.26,
        "Slide 1 of 9  ·  Court Stenographer Desk Visual Guide",
        font_name=FONT_SANS, font_size=10, color=C_MUTED,
    )

    # Slides 2..7: Screenshot + 4-Step Callouts
    screenshot_slides = [
        (
            "One-Time Setup",
            "Start the App & One-Time Bench Settings",
            "06_settings_guide.png",
            [
                ("Double-Click to Launch", "Open 'Start Court Stenographer.bat' (or the Desktop icon) to launch the desk in your browser."),
                ("Paste Gemini Key Once", "For full AI proofreading, Hindi/Telugu, and audio uploads, paste your key and click Save & Test Key."),
                ("Default Court & Sd/- Details", "Save Court Name, Judge Name, Judge Designation (used in Sd/- blocks), and Default Language."),
                ("Personal Shorthand Dictionary", "Add recurring short forms (like p/c or s.o.p.) so they expand cleanly everywhere."),
            ],
            "No Key Needed to Begin",
            "Free Browser Voice (Edge/Chrome), offline formatting, case files, and Word (.docx) export work immediately.",
        ),
        (
            "Tab 1 — Judge's Dictation",
            "Dictating Orders, Judgments, Notices & Letters",
            "01_judge_dictation_input.png",
            [
                ("Pick Active Case & Language", "Choose a case from the top strip (auto-fills header) and set English, Hindi, Telugu, or Auto-detect."),
                ("Optional Separate Translation", "Keep original script only, or choose English / Hindi / Telugu to append a separate translation section."),
                ("Speak or Tap Quick Stamps", "Click START MICROPHONE or tap stamps like 'Adjourned by consent' and 'I.A. allowed with costs'."),
                ("Choose Paper Type & Prepare", "Select ORDER, INTERIM ORDER, JUDGMENT, NOTICE, or LETTER, then click Prepare Finished Paper."),
            ],
            "Strict Non-Conversion Rule",
            "The assistant preserves whichever statutory code you dictate (BNS or IPC, BNSS or CrPC, BSA or Evidence Act).",
        ),
        (
            "Tab 1 — Finished Court Paper",
            "Reviewing Sd/- Signature, Please Confirm & Exports",
            "02_judge_finished_paper.png",
            [
                ("Formal Indian Court Layout", "Generates IN THE COURT OF..., Case No., versus, numbered paragraphs, operative direction, Sd/-, and closing line."),
                ("Check Please Confirm List", "Every [____] blank appears in the amber Please Confirm checklist and Jump to Next [____] locator."),
                ("Verify with Read Aloud & Undo", "Click Read Aloud Check to hear the order read back at a calm 0.94x pace, or Undo any edit."),
                ("Save or Export in 3 Formats", "Save to Case Files, download 1.5\"-margin Word (.docx), Plain Text (.txt), or Print / Save PDF."),
            ],
            "Word Export Polish",
            "Downloaded .docx files include right-aligned Page numbers, bold Q./A. turns, and crisp signature spacing.",
        ),
        (
            "Tab 2 — Record of Proceedings",
            "Verbatim Hearings, Witness Testimony & Exhibits",
            "03_record_proceedings.png",
            [
                ("Verbatim Mic + Timestamps", "Use Word-for-Word mode and optionally check 'Add time stamp to speaker lines' during live hearings."),
                ("1-Click Courtroom Labels", "Insert JUDGE:, COUNSEL FOR PETITIONER:, WITNESS:, Q:, A:, [inaudible], [sic], and -- End of record --."),
                ("Instant Shorthand & Find/Replace", "Click Expand Shorthand Now anytime, search/replace terms, or check live word and page counts."),
                ("Log Exhibits Straight to Case", "Click Log Exhibit to Case to append Ex. P-1 / Ex. D-1 directly into the active case file."),
            ],
            "Seamless Handoff",
            "Send proceedings directly to Tab 3 (Proofread & Format) or Tab 1 (Judge's Dictation) with one click.",
        ),
        (
            "Tab 3 — Proofread & Format",
            "Proofreading Drafts & Checking Decisions",
            "04_proofread_format.png",
            [
                ("Copy or Paste Any Draft", "Click Copy from Proceedings or paste rough shorthand notes and select Proofread, Proceedings, or Deposition."),
                ("Zero Fabrication Proofreading", "Fixes spelling, punctuation, and shorthand while strictly preserving spoken facts and BNS/IPC codes."),
                ("Inspect Changes Made", "The review card lists every cleanup made (shorthand expanded, speaker labels standardized)."),
                ("Resolve Needs Your Decision", "Any [____], [sic], [confirm], or [inaudible] items appear side-by-side for the Judge's final decision."),
            ],
            "Witness Depositions",
            "Deposition mode adds witness particulars blanks, R.O. & A.C. attestation, and witness/Judge signature lines.",
        ),
        (
            "Tab 4 — Case Files & Cause List",
            "Organizing Cause List, File Index & Chambers Notes",
            "05_case_files_cause_list.png",
            [
                ("Daily Cause List & Search", "See hearing dates, hearing times (e.g. 10:30 AM), stages, and filter by Today or Confidential."),
                ("Exhibits, File Index & Notes", "Record Exhibits, Case File Index rows (Date | Document | Pages), and dated Chambers Notes per case."),
                ("Filter Saved Papers by Status", "Filter saved records by Needs Proofread, Ready for Judge, or Signed & Sealed."),
                ("One-Click Reopen or Export", "Reopen any saved document back into Tab 1 or Tab 3, or export Word (.docx) / Plain Text (.txt)."),
            ],
            "100% Local Storage",
            "Everything is stored locally in data/cases.json and data/documents.json with no third-party database.",
        ),
    ]

    for idx, (eyebrow, title, shot, steps, note_t, note_b) in enumerate(screenshot_slides, start=2):
        slide = prs.slides.add_slide(blank_layout)
        _add_header_and_footer(slide, eyebrow, title, idx)
        _add_framed_screenshot(slide, shot, left=0.58, top=1.42, width=7.55)
        _add_callout_cards(
            slide,
            left=8.42,
            top=1.32,
            width=4.38,
            steps=steps,
            note_title=note_t,
            note_body=note_b,
        )

    # Slide 8: Built-in Helpers (4-Card Grid + Screenshot)
    s8 = prs.slides.add_slide(blank_layout)
    _add_header_and_footer(s8, "Everyday Productivity Tools", "Built-in Helpers That Save Chambers Time", 8)
    _add_framed_screenshot(s8, "03_record_proceedings.png", left=0.58, top=1.48, width=6.60)
    helpers = [
        ("Personal Shorthand & Instant Expand", "Define your own abbreviations once in Settings; click Expand Shorthand Now in Tab 2 anytime."),
        ("Read Aloud Check (0.94x Pace)", "Listen to any Order or Transcript read aloud in Indian English, Hindi, or Telugu while checking paper notes."),
        ("Find & Replace + Multi-Step Undo", "Fix a repeated name or date across long dictation in one click, with Undo snapshots on every editor."),
        ("Audio Recording Upload & Speed Control", "Upload MP3/WAV/M4A files to transcribe and replay right on screen at 0.75x, 1x, or 1.25x speed."),
    ]
    _add_callout_cards(
        s8,
        left=7.45,
        top=1.32,
        width=5.32,
        steps=helpers,
        note_title="Keyboard Shortcut",
        note_body="Press Ctrl + S anytime while typing to save your active Order, Judgment, or Proceedings draft immediately.",
    )

    # Slide 9: 3-Step Daily Checklist & Tips
    s9 = prs.slides.add_slide(blank_layout)
    _add_header_and_footer(s9, "Quick Reference", "3-Step Daily Checklist for Smooth Bench Work", 9)

    pillars = [
        (
            "STEP 1 · BEFORE SITTING",
            "Select Case & Language",
            [
                "1. Open Court Stenographer Desk from your Desktop icon.",
                "2. Pick today's case from the top Active Case bar (or add it in Tab 4).",
                "3. Verify Court Header, Judge Name, and Language (English / Hindi / Telugu).",
                "4. For confidential or in-camera hearings, tick Confidential and review the Tab 5 privacy note.",
            ],
            C_NAVY,
        ),
        (
            "STEP 2 · DICTATION & HEARING",
            "Capture Clearly & Pause Anytime",
            [
                "1. In Tab 1 (Judge's Dictation), click START MICROPHONE and speak naturally; Pause/Resume keeps your buffer.",
                "2. In Tab 2 (Proceedings), tap speaker buttons (JUDGE:, WITNESS:, Q:, A:) and mark [inaudible] or Ex. P-1.",
                "3. Use Quick Order Stamps and Personal Shorthand to move faster without typos.",
                "4. Click Prepare Finished Paper (Tab 1) or Proofread & Format (Tab 3).",
            ],
            C_OXBLOOD,
        ),
        (
            "STEP 3 · VERIFY & EXPORT",
            "Check Blanks & Print to Sign",
            [
                "1. Inspect every [____] item listed under Please Confirm or Needs Your Decision.",
                "2. Optionally run Read Aloud Check (0.94x) to catch missing amounts, dates, or party names.",
                "3. Save Document to Case Files (set status: Draft, Needs Proofread, Ready for Judge, or Signed & Sealed).",
                "4. Download Word (.docx), Plain Text (.txt), or click Print / Save PDF for physical signature.",
            ],
            C_BRASS,
        ),
    ]

    col_w = 3.92
    col_gap = 0.25
    start_x = 0.55
    for idx, (eyebrow, title, bullets, accent) in enumerate(pillars):
        x = start_x + idx * (col_w + col_gap)
        y = 1.45
        h = 4.65
        _add_rect(s9, x, y, col_w, h, C_IVORY, line_color=C_BORDER, line_pt=1.2)
        _add_rect(s9, x, y, col_w, 0.08, accent)
        _add_textbox(s9, x + 0.18, y + 0.18, col_w - 0.36, 0.26, eyebrow, font_name=FONT_SANS, font_size=10.5, color=accent, bold=True)
        _add_textbox(s9, x + 0.18, y + 0.44, col_w - 0.36, 0.45, title, font_name=FONT_SERIF, font_size=16, color=C_NAVY, bold=True)
        _add_rect(s9, x + 0.18, y + 0.94, col_w - 0.36, 0.015, C_BORDER)

        tb = s9.shapes.add_textbox(Inches(x + 0.18), Inches(y + 1.06), Inches(col_w - 0.36), Inches(h - 1.22))
        tf = tb.text_frame
        tf.word_wrap = True
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        for b_idx, line in enumerate(bullets):
            p = tf.paragraphs[0] if b_idx == 0 else tf.add_paragraph()
            p.space_before = Pt(0 if b_idx == 0 else 10)
            r = p.add_run()
            r.text = line
            r.font.name = FONT_SANS
            r.font.size = Pt(12)
            r.font.color.rgb = C_TEXT

    # Bottom tip strip on Slide 9
    _add_rect(s9, 0.55, 6.26, 12.23, 0.68, C_SLATE_CARD, line_color=C_BRASS, line_pt=1.1)
    _add_textbox(
        s9, 0.72, 6.36, 11.9, 0.48,
        "Remember: The assistant never guesses missing dates or amounts (always [____]) and never converts BNS/BNSS/BSA into IPC/CrPC/Evidence Act.",
        font_name=FONT_SANS, font_size=12.5, color=C_NAVY, bold=True,
    )

    prs.save(str(PPTX_OUT))
    return PPTX_OUT


# ---------------------------------------------------------------------------
# Part B: Narrated 1080p MP4 Walkthrough Video
# ---------------------------------------------------------------------------

async def _synthesize_edge_tts(text: str, out_mp3: Path) -> None:
    comm = edge_tts.Communicate(text, TTS_VOICE, rate=TTS_RATE)
    await comm.save(str(out_mp3))


def _synthesize_beat_wav(ffmpeg_exe: str, text: str, work_dir: Path, idx: int) -> tuple[Path, float]:
    mp3_path = work_dir / f"beat_{idx:02d}.mp3"
    wav_path = work_dir / f"beat_{idx:02d}.wav"
    try:
        asyncio.run(_synthesize_edge_tts(text, mp3_path))
        subprocess.run(
            [
                ffmpeg_exe, "-y", "-loglevel", "error",
                "-i", str(mp3_path),
                "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le",
                str(wav_path),
            ],
            check=True,
        )
    except Exception:
        # Offline fallback via Windows System.Speech
        ps_script = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$s.Rate = -1; "
            f"$s.SetOutputToWaveFile('{str(wav_path)}'); "
            f"$s.Speak('{text.replace(chr(39), chr(39)*2)}'); "
            "$s.Dispose()"
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", ps_script], check=True)
        norm_wav = work_dir / f"beat_{idx:02d}_norm.wav"
        subprocess.run(
            [
                ffmpeg_exe, "-y", "-loglevel", "error",
                "-i", str(wav_path),
                "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le",
                str(norm_wav),
            ],
            check=True,
        )
        shutil.move(str(norm_wav), str(wav_path))

    with wave.open(str(wav_path), "rb") as wf:
        duration = wf.getnframes() / float(wf.getframerate())
    return wav_path, duration


def _concat_wav_with_pads(
    beat_wavs: list[tuple[Path, float, float]],
    out_wav: Path,
) -> float:
    """Concatenate mono 44100Hz WAVs with exact trailing silence padding so video frames align 1:1."""
    sample_rate = 44100
    total_frames = 0
    with wave.open(str(out_wav), "wb") as out_wf:
        out_wf.setnchannels(1)
        out_wf.setsampwidth(2)
        out_wf.setframerate(sample_rate)
        for wav_path, _raw_dur, target_dur in beat_wavs:
            with wave.open(str(wav_path), "rb") as in_wf:
                pcm = in_wf.readframes(in_wf.getnframes())
            target_samples = int(round(target_dur * sample_rate))
            cur_samples = len(pcm) // 2
            if cur_samples < target_samples:
                pcm += b"\x00\x00" * (target_samples - cur_samples)
            elif cur_samples > target_samples:
                pcm = pcm[: target_samples * 2]
            out_wf.writeframes(pcm)
            total_frames += target_samples
    return total_frames / float(sample_rate)


def _smoothstep(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def build_video() -> tuple[Path, float]:
    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()

    font_eyebrow = _find_font(["segoeuib.ttf", "arialbd.ttf"], 22)
    font_header = _find_font(["georgiab.ttf", "georgia.ttf", "arialbd.ttf"], 36)
    font_step = _find_font(["segoeuib.ttf", "arialbd.ttf"], 24)
    font_sub = _find_font(["segoeui.ttf", "segoeuib.ttf", "arial.ttf"], 30)

    # Pre-load screenshots once
    loaded_shots: dict[str, Image.Image] = {}
    for scene in VIDEO_SCENES:
        if scene.screenshot not in loaded_shots:
            loaded_shots[scene.screenshot] = Image.open(SHOTS_DIR / scene.screenshot).convert("RGB")

    # Static parchment + header canvas
    base_canvas = Image.new("RGB", (VIDEO_W, VIDEO_H), HEX_PARCHMENT)
    draw_base = ImageDraw.Draw(base_canvas)
    draw_base.rectangle([0, 0, VIDEO_W, 96], fill=HEX_NAVY)
    draw_base.rectangle([0, 96, VIDEO_W, 100], fill=HEX_BRASS)

    dest_w = 1170
    dest_h = 780
    dest_x0 = (VIDEO_W - dest_w) // 2  # 375
    dest_y0 = 116                       # 116..896

    with tempfile.TemporaryDirectory() as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        beat_entries: list[tuple[VideoScene, SceneBeat, Path, float, float, int]] = []
        beat_idx = 0

        for scene in VIDEO_SCENES:
            for b_i, beat in enumerate(scene.beats):
                wav_path, raw_dur = _synthesize_beat_wav(ffmpeg_exe, beat.narration, tmp_dir, beat_idx)
                pad_after = 0.25 if b_i == 0 else 0.40
                frame_count = max(15, int(math.ceil((raw_dur + pad_after) * FPS)))
                exact_dur = frame_count / float(FPS)
                beat_entries.append((scene, beat, wav_path, raw_dur, exact_dur, frame_count))
                beat_idx += 1

        narration_wav = tmp_dir / "full_narration.wav"
        total_audio_sec = _concat_wav_with_pads(
            [(w, rd, ed) for (_s, _b, w, rd, ed, _fc) in beat_entries],
            narration_wav,
        )

        # Spawn ffmpeg reading raw RGB24 video on stdin + narration WAV
        cmd = [
            ffmpeg_exe,
            "-y",
            "-loglevel", "error",
            "-f", "rawvideo",
            "-vcodec", "rawvideo",
            "-s", f"{VIDEO_W}x{VIDEO_H}",
            "-pix_fmt", "rgb24",
            "-r", str(FPS),
            "-i", "-",
            "-i", str(narration_wav),
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "20",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", "192k",
            "-movflags", "+faststart",
            "-shortest",
            str(VIDEO_OUT),
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        assert proc.stdin is not None

        try:
            for scene, beat, _w, _rd, _ed, frame_count in beat_entries:
                src_img = loaded_shots[scene.screenshot]
                src_w, src_h = src_img.size  # 1440 x 960

                # Build static header + subtitle layout for this beat
                beat_bg = base_canvas.copy()
                dbg = ImageDraw.Draw(beat_bg)
                dbg.text((56, 14), "CHAMBERS WORKSTATION  ·  VIDEO WALKTHROUGH", font=font_eyebrow, fill=HEX_BRASS)
                dbg.text((56, 42), scene.title, font=font_header, fill=HEX_IVORY)

                # Step badge on right
                badge_w = 186
                badge_x0 = VIDEO_W - 56 - badge_w
                dbg.rounded_rectangle(
                    [badge_x0, 24, badge_x0 + badge_w, 72],
                    radius=8,
                    fill=HEX_OXBLOOD,
                    outline=HEX_BRASS,
                    width=2,
                )
                sb_bbox = dbg.textbbox((0, 0), scene.step_label, font=font_step)
                sb_w = sb_bbox[2] - sb_bbox[0]
                sb_h = sb_bbox[3] - sb_bbox[1]
                dbg.text(
                    (badge_x0 + (badge_w - sb_w) // 2, 24 + (48 - sb_h) // 2 - 3),
                    scene.step_label,
                    font=font_step,
                    fill=HEX_IVORY,
                )

                # Drop shadow + ivory paper frame around screenshot area
                dbg.rounded_rectangle(
                    [dest_x0 - 8, dest_y0 - 6, dest_x0 + dest_w + 10, dest_y0 + dest_h + 10],
                    radius=8,
                    fill=(218, 210, 194),
                )
                dbg.rectangle(
                    [dest_x0 - 6, dest_y0 - 6, dest_x0 + dest_w + 6, dest_y0 + dest_h + 6],
                    fill=HEX_IVORY,
                    outline=HEX_BORDER,
                    width=2,
                )

                # Bottom subtitle bar (y=914..1056)
                sub_x0, sub_y0, sub_x1, sub_y1 = 80, 916, VIDEO_W - 80, 1054
                dbg.rounded_rectangle(
                    [sub_x0, sub_y0, sub_x1, sub_y1],
                    radius=12,
                    fill=HEX_NAVY,
                    outline=HEX_BRASS,
                    width=3,
                )
                wrapped_lines = textwrap.wrap(beat.subtitle, width=84)[:2]
                line_heights = []
                line_widths = []
                for ln in wrapped_lines:
                    lb = dbg.textbbox((0, 0), ln, font=font_sub)
                    line_widths.append(lb[2] - lb[0])
                    line_heights.append(lb[3] - lb[1])
                total_text_h = sum(line_heights) + max(0, len(wrapped_lines) - 1) * 12
                cur_y = sub_y0 + ((sub_y1 - sub_y0) - total_text_h) // 2 - 4
                for ln, lw, lh in zip(wrapped_lines, line_widths, line_heights):
                    dbg.text(((VIDEO_W - lw) // 2, cur_y), ln, font=font_sub, fill=HEX_IVORY)
                    cur_y += lh + 12

                # Pre-bake subtle dim outside spotlight on source image so spotlight pops cleanly
                if beat.spotlight is not None:
                    sx0, sy0, sx1, sy1 = (
                        int(beat.spotlight[0] * src_w),
                        int(beat.spotlight[1] * src_h),
                        int(beat.spotlight[2] * src_w),
                        int(beat.spotlight[3] * src_h),
                    )
                    alpha_mask = Image.new("L", (src_w, src_h), 64)
                    ImageDraw.Draw(alpha_mask).rectangle([sx0, sy0, sx1, sy1], fill=0)
                    dim_overlay = Image.new("RGBA", (src_w, src_h), (22, 34, 53, 255))
                    dim_overlay.putalpha(alpha_mask)
                    shot_base = Image.alpha_composite(src_img.convert("RGBA"), dim_overlay).convert("RGB")
                    border_draw = ImageDraw.Draw(shot_base)
                    border_draw.rectangle([sx0, sy0, sx1, sy1], outline=HEX_BRASS, width=6)
                    border_draw.rectangle([sx0 + 3, sy0 + 3, sx1 - 3, sy1 - 3], outline=HEX_OXBLOOD, width=3)
                else:
                    shot_base = src_img

                z0, z1 = beat.zoom
                fx, fy = beat.focus

                for f_idx in range(frame_count):
                    t = f_idx / float(max(1, frame_count - 1))
                    ease = _smoothstep(t)
                    zoom = z0 + (z1 - z0) * ease
                    crop_w = src_w / zoom
                    crop_h = src_h / zoom
                    cx = src_w * (0.5 + (fx - 0.5) * ease)
                    cy = src_h * (0.5 + (fy - 0.5) * ease)
                    x0 = max(0.0, min(src_w - crop_w, cx - crop_w / 2.0))
                    y0 = max(0.0, min(src_h - crop_h, cy - crop_h / 2.0))

                    cropped = shot_base.crop((x0, y0, x0 + crop_w, y0 + crop_h))
                    resized = cropped.resize((dest_w, dest_h), Image.Resampling.BILINEAR)

                    frame = beat_bg.copy()
                    frame.paste(resized, (dest_x0, dest_y0))
                    proc.stdin.write(frame.tobytes())
        finally:
            proc.stdin.close()
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(f"ffmpeg failed with exit code {ret}")

    return VIDEO_OUT, total_audio_sec


def main() -> None:
    if not SHOTS_DIR.exists():
        raise FileNotFoundError(f"Missing screenshot folder: {SHOTS_DIR}")
    pptx_path = build_pptx()
    print(f"Generated PowerPoint: {pptx_path} ({pptx_path.stat().st_size:,} bytes)")
    video_path, duration = build_video()
    print(f"Generated Video: {video_path} ({video_path.stat().st_size:,} bytes, {duration:.2f}s)")


if __name__ == "__main__":
    main()
