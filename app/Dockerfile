FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN pip install --no-cache-dir fastapi==0.115.6 uvicorn==0.34.0 httpx==0.28.1 psycopg2-binary==2.9.10

COPY main.py /app/main.py
COPY tailor_api.py /app/tailor_api.py
COPY static /app/static
COPY default_profile.json /app/default_profile.json
COPY default_master_cv.json /app/default_master_cv.json

EXPOSE 8080

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8080"]
