FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY settlerail /app/settlerail
COPY simchain /app/simchain

RUN mkdir -p /logs/verifier

EXPOSE 8000

CMD ["sh", "-c", "python -m settlerail.seed && uvicorn settlerail.main:app --host 0.0.0.0 --port 8000"]
