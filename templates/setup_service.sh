#!/bin/bash
# nebula-manager — создание systemd-юнита Nebula на удалённом узле.
# Рендерится config/deployer.py::deploy_service (скрипт уходит по SSH stdin).
# Плейсхолдеры (двойные фигурные скобки): SERVICE_NAME (экранирован shlex.quote),
# SERVICE_CONTENT (отрендеренный templates/nebula.service). Heredoc с кавычками — без expansion.
cat > /etc/systemd/system/{{SERVICE_NAME}} << 'EOF'
{{SERVICE_CONTENT}}
EOF
systemctl daemon-reload
systemctl enable {{SERVICE_NAME}}
