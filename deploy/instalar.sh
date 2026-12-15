#!/usr/bin/env bash
# Instala o robô num servidor Ubuntu 24.04 novo. Rodar como root:
#   bash deploy/instalar.sh robo.SEUDOMINIO.com.br
set -euo pipefail

DOMINIO="${1:?Informe o endereço, ex.: bash deploy/instalar.sh robo.genbess.com.br}"
PASTA=/opt/robo-genbess
REPO=git@github.com:Genbess/Inteligencia-Comercial-Genbess.git  # repositório privado: precisa da chave de implantação (docs/SERVIDOR.md, passo 3)

echo "== 1. Atualizando o servidor e instalando o necessário"
apt-get update -y
apt-get install -y python3 python3-venv git sqlite3 ufw caddy

echo "== 2. Criando o usuário 'robo' (o robô não roda como administrador)"
id robo >/dev/null 2>&1 || useradd --system --home "$PASTA" --shell /usr/sbin/nologin robo

echo "== 3. Baixando o código"
if [ ! -d "$PASTA/.git" ]; then
  git clone "$REPO" "$PASTA" || { echo "Não consegui baixar o código. Confira a chave de implantação (docs/SERVIDOR.md, passo 3)."; exit 1; }
else
  git -C "$PASTA" pull --ff-only
fi
git config --global --add safe.directory "$PASTA"
mkdir -p "$PASTA/dados"

echo "== 4. Instalando as bibliotecas do Python"
python3 -m venv "$PASTA/.venv"
"$PASTA/.venv/bin/pip" install --upgrade pip
"$PASTA/.venv/bin/pip" install -r "$PASTA/requirements.txt" -r "$PASTA/requirements-analise.txt"

echo "== 5. Arquivo de senhas (.env)"
if [ ! -f "$PASTA/.env" ]; then
  cp "$PASTA/.env.example" "$PASTA/.env"
  SAL=$(python3 -c "import secrets; print(secrets.token_hex(32))")
  sed -i "s/^ROBO_SAL_IP=.*/ROBO_SAL_IP=$SAL/" "$PASTA/.env"
  echo "   Criado $PASTA/.env – preencha as chaves com: nano $PASTA/.env"
fi
chown -R robo:robo "$PASTA"
chmod 600 "$PASTA/.env"

echo "== 6. Serviço que mantém o robô ligado"
cp "$PASTA/deploy/robo-genbess.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable robo-genbess

echo "== 7. HTTPS e senha do painel"
sed "s/robo.SEUDOMINIO.com.br/$DOMINIO/" "$PASTA/deploy/Caddyfile" > /etc/caddy/Caddyfile
echo "   Falta trocar SENHA_CRIPTOGRAFADA em /etc/caddy/Caddyfile (veja docs/SERVIDOR.md)."

echo "== 8. Firewall: só SSH e HTTPS abertos"
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable

echo "== 9. Cópia de segurança diária do banco (guarda 14 dias)"
cat > /etc/cron.daily/robo-genbess-backup <<CRON
#!/bin/sh
mkdir -p $PASTA/dados/backup
sqlite3 $PASTA/dados/robo.db ".backup '$PASTA/dados/backup/robo-\$(date +%F).db'"
find $PASTA/dados/backup -name 'robo-*.db' -mtime +14 -delete
chown -R robo:robo $PASTA/dados/backup
CRON
chmod +x /etc/cron.daily/robo-genbess-backup

echo
echo "Pronto. Próximos passos (docs/SERVIDOR.md):"
echo "  1) nano $PASTA/.env               (preencher as chaves)"
echo "  2) caddy hash-password            (gerar a senha do painel e colar no /etc/caddy/Caddyfile)"
echo "  3) systemctl restart caddy && systemctl start robo-genbess"
echo "  4) abrir https://$DOMINIO"
