FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir ".[web]" && useradd --no-create-home app
USER app
EXPOSE 8000
CMD ["fatouracheck", "serve", "--host", "0.0.0.0"]
