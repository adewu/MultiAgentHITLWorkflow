FROM python:3.11-slim AS base

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/
COPY data/ ./data/

EXPOSE 8000

ENV ENV=production
ENV LOG_LEVEL=INFO

CMD ["uvicorn", "src.review.server:app", "--host", "0.0.0.0", "--port", "8000"]
