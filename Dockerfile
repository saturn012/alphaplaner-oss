FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY alphaplaner ./alphaplaner
COPY web ./web
COPY demo ./demo
RUN useradd --create-home --uid 10001 planner && mkdir -p /app/data && chown planner /app/data
USER planner
EXPOSE 8741 8755
CMD ["python", "-m", "alphaplaner", "serve"]
