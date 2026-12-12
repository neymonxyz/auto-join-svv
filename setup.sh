#!/data/data/com.termux/files/usr/bin/bash
set -e

echo "[*] Installing Python for Termux..."
pkg update -y
pkg install -y python

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -d "${SCRIPT_DIR}/.git" ] && command -v git >/dev/null 2>&1; then
    git -C "${SCRIPT_DIR}" config core.fileMode false || true
fi
chmod +x "${SCRIPT_DIR}/rj_svv.py"

if [ -n "${PREFIX:-}" ] && [ -d "${PREFIX}/bin" ] && [ -w "${PREFIX}/bin" ]; then
    cat > "${PREFIX}/bin/svv" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
exec python "${SCRIPT_DIR}/rj_svv.py" "\$@"
EOF
    chmod +x "${PREFIX}/bin/svv"
    echo "[+] Created command 'svv' (run 'svv' from anywhere in Termux)"
fi

if [ "${1:-}" != "--no-run" ]; then
    exec python "${SCRIPT_DIR}/rj_svv.py"
fi
