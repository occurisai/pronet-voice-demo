# Runs on amd64 and arm64. No secrets are baked in. The speech models are downloaded on first start, into /models.
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOST=0.0.0.0 PORT=8000 MODELS_DIR=/models HF_HOME=/models/hf
WORKDIR /app
COPY requirements.txt requirements-voice.txt ./
# The plain torch package brings gigabytes of GPU libraries on Linux; this one is CPU only.
RUN pip install --no-cache-dir "$(grep ^torch== requirements-voice.txt)" --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir -r requirements-voice.txt
COPY bank/ bank/
COPY voice/ voice/
COPY phone/ phone/
COPY static/ static/
COPY server.py desk.py auth.py cli.py ./
RUN useradd --uid 10001 --no-create-home app && mkdir /models && chown app /models
USER app
VOLUME /models
EXPOSE 8000
# The first start downloads about 1.5 GB and prepares the fixed sentences.
HEALTHCHECK --interval=30s --timeout=3s --start-period=20m \
  CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/health')"]
CMD ["python", "server.py"]
