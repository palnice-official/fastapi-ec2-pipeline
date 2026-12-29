FROM python:3.12-slim

WORKDIR /app

# Send logs straight to stdout so "docker logs" shows them immediately.
ENV PYTHONUNBUFFERED=1

# Dependencies change rarely, so they get their own cached layer before the code.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Do not run the app as root.
RUN useradd --create-home appuser
USER appuser

COPY app ./app

# Kept last because it changes on every build. The pipeline passes the commit SHA.
ARG APP_VERSION=dev
ENV APP_VERSION=$APP_VERSION

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
