FROM python:3.11-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

COPY orchestrator/requirements.txt ./requirements.txt
COPY orchestrator/requirements.lock.txt ./requirements.lock.txt

RUN pip install --no-cache-dir -r requirements.txt -c requirements.lock.txt

COPY orchestrator ./orchestrator

EXPOSE 8000


RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid 10001 --create-home app

ENV HOME=/home/app
USER app

HEALTHCHECK --interval=10s --timeout=3s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(urllib.request.urlopen('http://localhost:8000/health').status != 200)"

CMD ["uvicorn", "orchestrator.main:app", "--host", "0.0.0.0", "--port", "8000"]
