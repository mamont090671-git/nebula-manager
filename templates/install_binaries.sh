#!/bin/bash
# nebula-manager — установка бинарников Nebula на удалённом узле.
# Рендерится config/deployer.py::deploy_binaries (скрипт уходит по SSH stdin).
# Плейсхолдеры (двойные фигурные скобки): REMOTE_DIR, URL, ARCHIVE — значения
# экранированы shlex.quote на стороне Python до подстановки.
set -e
REMOTE_DIR={{REMOTE_DIR}}
mkdir -p "$REMOTE_DIR"
TMPDIR=$(mktemp -d)
trap 'rm -rf "$TMPDIR"' EXIT
curl -fsSL --retry 3 --retry-delay 2 {{URL}} -o "$TMPDIR/{{ARCHIVE}}"
tar xzf "$TMPDIR/{{ARCHIVE}}" -C "$TMPDIR"
for bin in nebula nebula-cert; do
    src=$(find "$TMPDIR" -name "$bin" -type f ! -name "*_test" 2>/dev/null | head -1)
    if [ -n "$src" ]; then
        dest="$REMOTE_DIR/$bin"
        cp -v "$src" "$dest".new
        chmod +x "$dest".new
        mv -f "$dest".new "$dest"
    fi
done
