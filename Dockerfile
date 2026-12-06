# Occupancy API + panel.
# Repo kokunde requirements.txt yok; Fly cerceve bulamadi, bu dosya backend'i kurar.
# frontend, backend/app/main.py icindeki kok/frontend yoluna kopyalanir.
FROM python:3.12-slim-bookworm

WORKDIR /app

COPY backend/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY backend /app/backend
COPY frontend /app/frontend

WORKDIR /app/backend
EXPOSE 8080
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
