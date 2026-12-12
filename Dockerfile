# MTTS 跨平台容器镜像（Linux，CPU）
# 构建： docker build -t mtts .
# 运行： docker run -d --name mtts -p 8399:8399 -v mtts-data:/data mtts
# 模型持久化在 /data，首次启动会自动下载（约 700MB）
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MTTS_HOME=/data \
    HF_HOME=/data/hf \
    MTTS_HOST=0.0.0.0 \
    MTTS_PORT=8399

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/mtts
COPY pyproject.toml README.md ./
COPY mtts ./mtts

# Linux 上 PyPI 的 torch 会拖入巨大的 CUDA 依赖，容器里用官方 CPU 轮子
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch torchaudio \
 && pip install . \
 && pip install "https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl"

VOLUME ["/data"]
EXPOSE 8399

HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if b'\"ready\":true' in urllib.request.urlopen('http://127.0.0.1:8399/health', timeout=4).read() else 1)"

CMD ["mtts", "serve", "--host", "0.0.0.0"]
