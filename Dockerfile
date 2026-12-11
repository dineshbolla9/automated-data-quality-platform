# syntax=docker/dockerfile:1
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-deps -e .
COPY rulesets ./rulesets
COPY app ./app
RUN useradd --create-home appuser && mkdir -p data reports && chown -R appuser /app
USER appuser
# Generate the synthetic demo data at build time so the UI works immediately
RUN dqp demo --output data/demo
EXPOSE 8000 8501
CMD ["uvicorn", "dqp.api:app", "--host", "0.0.0.0", "--port", "8000"]
