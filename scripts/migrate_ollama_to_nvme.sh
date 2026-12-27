#!/usr/bin/env bash
set -euo pipefail

# Migra os modelos do Ollama de /mnt/hd/ollama-models (HD SATA) para /opt/ollama-models (SSD NVMe).
# NÃO apaga /mnt/hd/ollama-models: mantenha como backup até validar ollama list e benchmark.

SRC="/mnt/hd/ollama-models"
DST="/opt/ollama-models"
OVERRIDE="/etc/systemd/system/ollama.service.d/override.conf"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Execute com: sudo bash $0"
  exit 1
fi

if [[ ! -d "${SRC}" ]]; then
  echo "Erro: diretório de origem não encontrado: ${SRC}"
  exit 1
fi

echo "1) Parando o serviço ollama..."
systemctl stop ollama

echo "2) Copiando modelos para ${DST}..."
mkdir -p "${DST}"
rsync -aHAX --info=progress2 "${SRC}/" "${DST}/"

echo "3) Conferindo contagem de arquivos..."
SRC_COUNT="$(find "${SRC}" -type f | wc -l)"
DST_COUNT="$(find "${DST}" -type f | wc -l)"
echo "   origem=${SRC_COUNT} destino=${DST_COUNT}"
if [[ "${SRC_COUNT}" -ne "${DST_COUNT}" ]]; then
  echo "Erro: contagem divergente! Abortando antes de alterar o serviço."
  systemctl start ollama
  exit 1
fi

echo "4) Ajustando permissões para ollama:ollama..."
chown -R ollama:ollama "${DST}"

echo "5) Atualizando ${OVERRIDE}..."
mkdir -p "$(dirname "${OVERRIDE}")"
cat > "${OVERRIDE}" <<EOF
[Service]
Environment="OLLAMA_MODELS=${DST}"
ReadWritePaths=${DST}
EOF

echo "6) Recarregando systemd e iniciando ollama..."
systemctl daemon-reload
systemctl start ollama
sleep 2

echo "7) Validando ollama list..."
ollama list

echo ""
echo "Migração concluída. O diretório antigo (${SRC}) FOI MANTIDO intacto."
echo "Próximos passos:"
echo "  ollama pull qwen3:4b-instruct-2507-q4_K_M"
echo "  ollama pull qwen3-vl:4b-instruct"
echo "Só depois de validar o benchmark, remova ${SRC} manualmente se desejar."
