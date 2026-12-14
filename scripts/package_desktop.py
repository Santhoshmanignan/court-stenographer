"""Build reproducible desktop downloads from an explicit list of public files."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
COMMON = [
    "requirements.txt",
    "app/__init__.py",
    "app/docx_exporter.py",
    "app/gemini_service.py",
    "app/launcher.py",
    "app/legal_formatter.py",
    "app/main.py",
    "app/protection.py",
    "app/storage.py",
    "app/workspace.py",
    "app/static/index.html",
    "app/static/app.js",
    "app/static/desk.js",
    "app/static/styles.css",
]
PLATFORMS = {
    "Windows": (
        [
            "Start Court Stenographer.bat",
            "Create Desktop Shortcut.vbs",
            "Android USB.bat",
        ],
        """Windows 10 or 11
1. Extract all files to a writable folder. Open that folder.
2. Install Python 3.12 from python.org and select Add Python to PATH.
3. Double-click Start Court Stenographer.bat. Allow time for setup.
4. Optional - double-click Create Desktop Shortcut.vbs.""",
    ),
    "Ubuntu": (
        ["Start_Court_Stenographer.sh", "Create_Ubuntu_Shortcut.sh"],
        """Ubuntu 24.04 LTS
1. Extract the ZIP. Open a terminal in the folder containing this file.
2. Run these commands one at a time.
   sudo apt update
   sudo apt install python3 python3-venv python3-pip
   bash Start_Court_Stenographer.sh
3. Optional - run bash Create_Ubuntu_Shortcut.sh to add a shortcut.""",
    ),
}


def build(platform, destination):
    extras, steps = PLATFORMS[platform]
    guide = f"""Court Stenographer Desk
{steps}

First setup needs internet to install Python packages. Keep the launcher
open while working. Your browser opens http://127.0.0.1:8765/ on this PC.

Your local data folder is separate from your web account. Back it up
before updating. Enable desk encryption in Settings on a shared PC.
For Gemini, add your own key in Settings. The website key is excluded.
Gemini and browser voice can send data online. Choose Local only for
offline typing and formatting. Offline voice needs a supported browser
and installed language.
"""
    with ZipFile(destination, "w") as archive:
        for name in COMMON + extras + ["START HERE.txt"]:
            data = (
                guide.encode()
                if name == "START HERE.txt"
                else (ROOT / name).read_bytes()
            )
            entry = ZipInfo("Court-Stenographer/" + name)
            entry.create_system = 3
            entry.external_attr = (0o100755 if name.endswith(".sh") else 0o100644) << 16
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED)


if __name__ == "__main__":
    (ROOT / "downloads").mkdir(exist_ok=True)
    for platform in PLATFORMS:
        build(platform, ROOT / "downloads" / f"Court-Stenographer-{platform}.zip")
