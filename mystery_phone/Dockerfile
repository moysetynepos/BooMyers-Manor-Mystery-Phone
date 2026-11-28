FROM ghcr.io/home-assistant/base-python:3.14-alpine3.24

RUN apk add --no-cache ffmpeg

WORKDIR /app
COPY . /app
RUN chmod a+x /app/run.sh

CMD ["/app/run.sh"]
