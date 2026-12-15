FROM python:3.13-slim
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PLANS_PATH=/srv/plans.json ENABLE_SCHEDULER=0
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY plans.json ./plans.json
# Only the host's own proxy can reach this port, so its word on who the visitor is can be trusted: rate limits need it.
CMD exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips '*'
