# The real Home Assistant, with pytest on top.
FROM ghcr.io/home-assistant/home-assistant:2026.12.3
COPY requirements.txt /tmp/requirements.txt
# Only from PyPI, and only these files.
RUN PIP_EXTRA_INDEX_URL= pip install --index-url https://pypi.org/simple --no-cache-dir --no-deps --require-hashes -r /tmp/requirements.txt
ENV PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
WORKDIR /src
ENTRYPOINT ["python", "-m", "pytest", "-p", "no:cacheprovider"]
