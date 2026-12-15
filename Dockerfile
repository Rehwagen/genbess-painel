FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PAINEL_HOST=0.0.0.0 \
    PAINEL_PORTA=8080 \
    PAGINA_ATUALIZAR_AO_INICIAR=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements-analise.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-analise.txt

COPY . .
RUN mkdir -p dados/pagina dados/analise

EXPOSE 8080

HEALTHCHECK --interval=60s --timeout=10s --start-period=90s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/saude', timeout=5)"

CMD ["python", "-m", "robo_genbess", "site"]