# ==============================================================================
# SENTINEL - Production Multi-Stage Dockerfile
# Containerized AI Notification Router & Scam Interception Engine
# ==============================================================================

FROM python:3.11-slim as base

# Prevent Python from writing .pyc files and enable unbuffered logging
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DEBIAN_FRONTEND=noninteractive

WORKDIR /app

# Install system dependencies: Tesseract OCR (with English & Hindi packs), ffmpeg, and build utilities
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-eng \
    tesseract-ocr-hin \
    ffmpeg \
    libgl1 \
    libglib2.0-0 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install Python requirements
COPY code/requirements.txt /app/code/requirements.txt
RUN pip install --upgrade pip && \
    pip install -r /app/code/requirements.txt

# Copy application source code and dataset
COPY code /app/code
COPY dataset /app/dataset

# Create cache and persistent data directories
RUN mkdir -p /app/code/.cache /app/code/static

# Expose FastAPI HTTP & WebSocket port
EXPOSE 8000

# Health check to ensure API responsiveness
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD curl -f http://localhost:8000/api/health || exit 1

# Launch SENTINEL real-time FastAPI Server
CMD ["python", "code/main.py", "--serve", "--host", "0.0.0.0", "--port", "8000"]
