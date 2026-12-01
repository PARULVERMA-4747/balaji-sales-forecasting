# Steps 27-28: the same image runs everywhere (laptop -> CI -> Render)
FROM python:3.11-slim
WORKDIR /app
# small cloud machines: use 1 CPU thread so ML training does not get stuck
ENV OMP_NUM_THREADS=1 LOKY_MAX_CPU_COUNT=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Build data -> SQL database -> model -> dashboard inside the image; refuse to build if any test fails
RUN python src/generate_data.py && python src/build_db.py && python src/train.py && python src/build_app.py && pytest -q
ENV PORT=8000
EXPOSE 8000
CMD ["sh", "-c", "uvicorn src.api:app --host 0.0.0.0 --port ${PORT}"]
