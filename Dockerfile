FROM apify/actor-python:3.11
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /usr/src/app
COPY requirements.txt ./
RUN python -m pip install --disable-pip-version-check --no-cache-dir -r requirements.txt
COPY src ./src
COPY .actor ./.actor
CMD ["python", "-m", "src.entrypoint"]
