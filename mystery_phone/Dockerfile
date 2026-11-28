FROM ghcr.io/home-assistant/base-python:3.14-alpine3.24

RUN apk add --no-cache ffmpeg

WORKDIR /app
COPY . /app
COPY rootfs /
RUN chmod a+x /etc/s6-overlay/s6-rc.d/boomyers-mystery-phone/run
