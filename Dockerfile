# Packages the read-only forecast API. The pipeline itself runs outside Docker.
#   docker build -t demand-api .
#   docker run -p 8000:8000 -v "${PWD}/data:/data:ro" demand-api
FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir -e .
ENV DEMAND_DATA_DIR=/data
USER nobody
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "demand_platform.api:app", "--host", "0.0.0.0", "--port", "8000"]
