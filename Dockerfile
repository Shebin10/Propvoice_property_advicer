FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN pip install --no-cache-dir uv==0.7.3
COPY pyproject.toml .python-version ./
COPY src ./src
RUN uv pip install --system .
EXPOSE 8000
CMD ["uvicorn", "skyline.main:app", "--host", "0.0.0.0", "--port", "8000"]
