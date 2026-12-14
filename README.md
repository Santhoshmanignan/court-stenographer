# Court Stenographer Desk

For the hosted family pilot, see [Web setup and privacy limits](WEB.md).


A simple, big-button **Personal Stenographer for an Hon'ble Judge in India** — built for non-technical users, supporting **English, Hindi (Devanagari), and Telugu**, **Word (`.docx`) / Plain Text (`.txt`) / Print-PDF** export, and modular **Antigravity Agent Skills** inside `.agents/skills/`.

---

## Desktop downloads

[Windows ZIP](https://raw.githubusercontent.com/Santhoshmanignan/court-stenographer/web-family/downloads/Court-Stenographer-Windows.zip) · [Ubuntu ZIP](https://raw.githubusercontent.com/Santhoshmanignan/court-stenographer/web-family/downloads/Court-Stenographer-Ubuntu.zip)

Extract the archive and read **START HERE.txt**. Local files stay separate from web accounts. Desktop Gemini requires your own key.

Maintainers can refresh both archives with `python scripts/package_desktop.py` after desktop changes.

## Installation Guide

### Windows (10 / 11)

1. **Install Python 3.11+:**
   - Download from [python.org/downloads](https://www.python.org/downloads/) (tick **"Add Python to PATH"** during install).
2. **Download or Clone this Project:**
   ```powershell
   git clone https://github.com/Santhoshmanignan/court-stenographer.git
   cd court-stenographer
   ```
   *(Or click **Code -> Download ZIP** on GitHub and extract it.)*
3. **Install Dependencies (one-time):**
   ```powershell
   python -m pip install -r requirements.txt
   ```
4. **Create a Desktop Icon (optional):**
   - Double-click **`Create Desktop Shortcut.vbs`** to place a **Court Stenographer** icon on the Desktop.
5. **Start the App:**
   - Double-click **`Start Court Stenographer.bat`** (or the Desktop icon). It starts the local server and opens `http://127.0.0.1:8765/` in Edge/Chrome automatically.

---

### Ubuntu (22.04 / 24.04+)

1. **Install Python 3, pip, and venv (one-time):**
   ```bash
   sudo apt update
   sudo apt install -y python3 python3-pip python3-venv git
   ```
2. **Clone this Project & Create a Virtual Environment:**
   ```bash
   git clone https://github.com/Santhoshmanignan/court-stenographer.git
   cd court-stenographer
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
3. **Start the App:**
   ```bash
   chmod +x Start_Court_Stenographer.sh Create_Ubuntu_Shortcut.sh
   ./Start_Court_Stenographer.sh
   ```
   *(Optional)* Run `./Create_Ubuntu_Shortcut.sh` to place a **Court Stenographer** launcher on your Ubuntu Desktop (right-click the icon -> **Allow Launching** if prompted).
   - Under **Settings & Guide**, enable **Local only** to keep processing on this PC. Microphone use requires on-device browser support and an installed language. Otherwise type and format locally. Ordinary browser voice may send audio to a remote service.

---

### One-Time Gemini AI Setup (Windows & Ubuntu)

1. Open **Tab 5 (`5. Settings & Guide`)**.
2. Click **Open Google AI Studio**, create/copy your Gemini API key, paste it into **Gemini API Key**, and click **Save & Test Key**.
3. Set your **Default Dictation Language** (`English (India)`, `Hindi`, `Telugu`, or `Auto`), **Hon'ble Judge's Name**, and **Judge's Designation** for `Sd/-` signature blocks.

---

## Using Judge’s Dictation

After updating, install the dependencies again, restart the PC app and press Ctrl+F5. Check the court and judge details already saved in Settings. Use a test sentence without case information first.

1. Choose a case or start with a blank sheet. Select the document type and language. The app chooses the live model. Settings lets you select the drafting model and test the key, drafting, live connection and audio upload separately. Tests use API quota.
2. Press **Alt+M** and wait for the listening indicator before speaking. Check the input meter. Use **Alt+P** to pause or resume, then **Alt+M** to stop. Wait for the final words to appear in the notes. If the connection drops, check the last sentence and repeat any missing words.
3. Optional English voice commands work as separate phrases. They include “new paragraph”, “full stop”, “undo last sentence” and “pause dictation”. Keep commands off when those words should be recorded literally.
4. Check the notes against the speaker or recording. Press **Alt+D** to prepare the draft. Compare the draft with the notes, resolve blanks and verify names, dates, amounts, statutory references and operative directions. Automated flags can miss errors. Save a version and use A4 preview before printing.

### Confidentiality and recovery

- Gemini sends material to Google. Browser speech may also use a remote service. For restricted matters use **Local only** and type the notes. Enable recording retention only when permitted. Local recording retention does not stop live audio being sent for transcription.
- Recovery drafts are saved per case. Avoid editing the same case on two devices at once. Case Files includes register and document backups. Use the unlocked app to restore encrypted backups.
- Desk encryption is optional. In Settings choose a strong passphrase of at least eight characters. The desk locks after 15 minutes of inactivity. Keep a secure copy of the entire closed app's `data/` folder, including `lock.json`, and keep the passphrase separately. Losing either can prevent recovery. Exported files and prior external backups remain outside desk protection.
- On Windows you can move the Gemini key into Credential Manager. It is separate from the data backup and may need to be entered again on another PC.

### Android over USB

Enable desk encryption first. Keep the PC app running. Install Android SDK Platform Tools with `adb` on PATH. Connect a trusted Android phone by USB, enable USB debugging and approve the PC on the phone. Run **Android USB.bat** on the PC, open `http://127.0.0.1:8765/` in Chrome on the phone and unlock the desk. Allow microphone access when prompted. This uses the PC app. Press a key in the batch window to disconnect, then disable USB debugging.

## What Each Tab Does

- **1. Judge's Dictation** supports orders, interim orders, judgments, notices and letters in English, Hindi or Telugu. Review the dictated notes, draft, `[____]` blanks and **Please Confirm** checklist together.
- **2. Record of Proceedings:** Word-for-word courtroom recording with `JUDGE:`, `COUNSEL FOR PETITIONER:`, `COUNSEL FOR RESPONDENT:`, `WITNESS:`, `PUBLIC PROSECUTOR:`, `COURT MASTER:`, `Q:`, `A:`, exact notations (`[inaudible]`, `[unclear: word?]`, `[crosstalk]`, `[pause]`, `[witness sworn in]`, `[exhibit marked: Ex. P-1]`, `[document handed up]`, `[sic]`, `[confirm]`), optional timestamps, and `-- End of record --`.
- **3. Proofread & Format:** Cleans spelling, punctuation, and shorthand (`u/s`, `r/w`, `Ld.`, `adj.`, plus your **Personal Shorthand Dictionary**) without altering testimony or converting BNS/BNSS/BSA to IPC/CrPC/Evidence Act, and lists **Changes Made & Needs Your Decision**.
- **4. Case Files & Cause List:** Keeps your Daily Cause List (Date & Hearing Time), Exhibit logs, **Case File Index** (Date, Description, Page Nos.), dated **Chambers Notes**, and saved documents locally inside `data/`.
- **5. Settings & Guide:** Gemini API setup, confidentiality reminder, court/bench defaults, and personal shorthand shortcuts.

---

## Training Video & Slide Guide

- **Narrated Video Walkthrough:** [`Court_Stenographer_Walkthrough.mp4`](./Court_Stenographer_Walkthrough.mp4) — 1080p step-by-step narrated tour.
- **PowerPoint Visual Deck:** [`Court_Stenographer_Guide.pptx`](./Court_Stenographer_Guide.pptx) — 9-slide widescreen guide with screenshots and daily checklists.
- **Interactive Browser Slides:** [`Court_Stenographer_Slides.html`](./Court_Stenographer_Slides.html) — Open directly in Chrome/Edge to step through the 9-slide guide or print as PDF.

---

## Included Antigravity Skills

Inside `.agents/skills/`:
- `court-stenographer` — Complete Judge-first Indian court stenographer skill
- `court-live-dictation` — Real-time verbatim & smart dictation protocols
- `court-transcript-preparation` — Proofreading, shorthand expansion (`indian-legal-abbreviations.md`), and deposition formatting
- `court-judgment-order-drafting` — Indian court Judgment, Order, Notice & Correspondence templates (`indian-court-templates.md`)
- `court-record-schedule-support` — Case file indexing, exhibit tracking, and judicial confidentiality rules

## Recover a damaged case register

In **Case Files**, choose a dated backup and click **Restore selected backup**. The app preserves the damaged register.

For command-line recovery of an unencrypted register, close the app. Open a terminal in this project folder and run `python -m app.storage --list-backups`.
Choose the dated filename you want and run `python -m app.storage --restore BACKUP_FILENAME`, then restart the app.
The previous register stays in `data/` and case snapshots stay in `data/backups/`. These files contain confidential case material.
