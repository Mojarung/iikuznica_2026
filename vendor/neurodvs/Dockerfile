FROM ghcr.io/astral-sh/uv:0.13.5@sha256:32a7bb39b496babbd997b0a39a4d66c126bdaf5661b302bf6f06abda8deca6ff AS uv
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b
COPY --from=uv /uv /bin/uv
WORKDIR /mock
COPY requirements.txt ./
RUN uv run --no-project --with-requirements requirements.txt python -c 'import fastapi, uvicorn'
COPY . ./
ENTRYPOINT ["uv", "run", "--offline", "--no-project", "--with-requirements", "requirements.txt"]
