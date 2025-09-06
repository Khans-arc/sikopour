# ---------- Base ----------
FROM python:3.12-slim

# Avoid Python writing .pyc, and buffer
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Create app dir
WORKDIR /app

# System deps (uncomment if you hit build issues with crypto libs)
# RUN apt-get update && apt-get install -y --no-install-recommends \
#     build-essential \
#     && rm -rf /var/lib/apt/lists/*

# Copy & install deps first (better layer caching)
COPY requirements.txt .
RUN pip install --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Copy source
COPY . .

# Make a data dir for SQLite when using a mounted volume
RUN mkdir -p /data

# Env defaults (override at runtime)
ENV HOST=0.0.0.0 \
    PORT=8000 \
    SECRET_KEY=supersecretjwtkey_change_me \
    DATABASE_URL=sqlite:////data/sikopour_chat.db \
    ACCESS_TOKEN_EXPIRE_MINUTES=60

EXPOSE 8000

# Start app (1 worker is fine for SQLite and WebSockets; scale later if needed)
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
