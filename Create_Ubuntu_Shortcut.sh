#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
DESKTOP_DIR="${HOME}/Desktop"
mkdir -p "${DESKTOP_DIR}"
chmod +x "${PROJECT_DIR}/Start_Court_Stenographer.sh"

SHORTCUT="${DESKTOP_DIR}/Court-Stenographer.desktop"
cat > "${SHORTCUT}" <<EOF
[Desktop Entry]
Type=Application
Name=Court Stenographer
Comment=Open Court Stenographer Desk
Exec="${PROJECT_DIR}/Start_Court_Stenographer.sh"
Path=${PROJECT_DIR}
Terminal=true
Categories=Office;
EOF

chmod +x "${SHORTCUT}"
echo "Created Desktop shortcut at ${SHORTCUT}"
echo "If Ubuntu asks, right-click the Desktop icon and choose 'Allow Launching'."
