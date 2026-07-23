FROM python:3.12-slim

WORKDIR /app

# Install deps first (separate layer for caching)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy source
COPY agent/       ./agent/
COPY server/      ./server/
COPY supervisor_client/ ./supervisor_client/

EXPOSE 8000

CMD ["uvicorn", "server.main:app", "--host", "0.0.0.0", "--port", "8000"]
