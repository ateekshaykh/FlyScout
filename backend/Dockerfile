# FlyScout - backend image.
#
# Build once the airport semantic-search index exists locally (it's baked
# into the image via COPY below, gitignored but NOT dockerignored):
#   .venv\Scripts\python.exe scripts\build_airport_index.py
#
# Build & run (see README.md for the full docker-compose flow):
#   docker build -t flyscout-backend .
#   docker run --env-file .env -p 8000:8000 flyscout-backend

FROM python:3.12-slim

WORKDIR /app

# Install deps first so this layer is cached across code-only changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
