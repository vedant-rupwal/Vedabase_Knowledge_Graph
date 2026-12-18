FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MODEL_DIR=/data/models \
    MODEL_CONTEXT_WINDOW=4096 \
    MODEL_THREADS=2 \
    MODEL_BATCH_THREADS=2 \
    MAX_CONCURRENT_REQUESTS=1 \
    PORT=7860

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential cmake ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt /app/requirements.txt

# llama-cpp-python is built for portable CPU execution.  GGUF weights are
# downloaded at runtime into the Space container, never into this repository.
RUN CMAKE_ARGS="-DGGML_NATIVE=OFF" pip install --upgrade pip \
    && CMAKE_ARGS="-DGGML_NATIVE=OFF" pip install -r /app/requirements.txt

COPY app.py /app/app.py

EXPOSE 7860
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "7860", "--workers", "1"]
