# Alternative free hosting (Hugging Face Spaces Docker, Oracle VM, VPS, Fly.io...)
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src ./src
EXPOSE 8765
CMD ["gunicorn", "--chdir", "src", "app:app", "--bind", "0.0.0.0:8765", "--workers", "1", "--threads", "4"]
