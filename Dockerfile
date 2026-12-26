
FROM python:3.12-slim

WORKDIR /srv

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY app app

USER nobody

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 4 --backlog 4096 --no-access-log --timeout-keep-alive 75"]
