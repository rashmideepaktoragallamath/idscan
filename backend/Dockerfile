FROM python:3.11-slim

# libs that OpenCV / Paddle need at runtime
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# Download the OCR models at build time so the server starts fast and offline.
RUN python -c "from app.ocr import warm_up; warm_up()" || true

ENV ALLOWED_ORIGINS=http://localhost:3000
EXPOSE 8000
# One worker: the OCR model lives in RAM once. Concurrency is limited inside the app.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
