FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

COPY backend /app/backend
COPY sandbox-app /app/sandbox-app
COPY evals /app/evals

WORKDIR /app/backend
ENV PYTHONPATH=/app/backend
ENV SANDBOX_REPO_PATH=/app/sandbox-app

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
