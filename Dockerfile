# The Syncline API (syncline-backend), built from the repo root so it can include the shared plan list.
# The website is not in this image: it deploys to Firebase Hosting.
FROM python:3.13-slim
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PLANS_PATH=/srv/plans.json ENABLE_SCHEDULER=0
COPY syncline-backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY syncline-backend/app ./app
COPY syncline-frontend/shared/plans.json ./plans.json
CMD exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers
