"""gridtracker-publish: run by GridTracker2's call roster hook (cr-alert.sh / cr-alert.bat).

Reads cr-alert.json and publishes it unchanged, retained, to MQTT for the
hass-gridtracker Home Assistant integration. It never prints and always exits 0,
so GridTracker is never upset by it; problems go to gridtracker-publish.log
next to the roster file.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import logging
import os
import socket
import ssl
from logging.handlers import RotatingFileHandler
from pathlib import Path

import paho.mqtt.publish

LOG_NAME = "gridtracker-publish.log"
_TRUE = {"1", "true", "yes", "on"}
_LOGGER = logging.getLogger("gridtracker_publish")


def build_topic(prefix: str, host: str | None) -> str:
    """`<prefix>/<short hostname>/roster`."""
    name = (host or socket.gethostname()).split(".")[0]
    return f"{prefix}/{name}/roster"


def publish(
    payload: str,
    topic: str,
    *,
    host: str,
    port: int,
    username: str | None,
    password: str | None,
    tls: bool,
    timeout: float = 5.0,
) -> None:
    """Publish once, retained, QoS 1; raises on failure."""
    socket.setdefaulttimeout(timeout)
    chatter = io.StringIO()  # paho prints on disconnect; keep the console silent
    try:
        with contextlib.redirect_stdout(chatter), contextlib.redirect_stderr(chatter):
            paho.mqtt.publish.single(
                topic,
                payload,
                qos=1,
                retain=True,
                hostname=host,
                port=port,
                auth={"username": username, "password": password} if username else None,
                tls={"tls_version": ssl.PROTOCOL_TLS_CLIENT} if tls else None,
                keepalive=10,
            )
    finally:
        if text := chatter.getvalue().strip():
            _LOGGER.info("paho: %s", text)


def _args(argv: list[str] | None) -> argparse.Namespace:
    env = os.environ
    parser = argparse.ArgumentParser(prog="gridtracker-publish", add_help=True)
    parser.add_argument("--file", default="cr-alert.json")
    parser.add_argument("--host", default=env.get("MQTT_HOST", "localhost"))
    parser.add_argument("--port", type=int, default=int(env.get("MQTT_PORT", "1883")))
    parser.add_argument("--username", default=env.get("MQTT_USERNAME"))
    parser.add_argument("--password", default=env.get("MQTT_PASSWORD"))
    parser.add_argument(
        "--tls",
        action="store_true",
        default=env.get("MQTT_TLS", "").strip().lower() in _TRUE,
    )
    parser.add_argument("--prefix", default="gridtracker")
    parser.add_argument("--topic")
    parser.add_argument("--log")
    return parser.parse_args(argv)


def _setup_log(path: Path) -> None:
    handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=1)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    _LOGGER.handlers[:] = [handler]
    _LOGGER.setLevel(logging.INFO)
    _LOGGER.propagate = False


def main(argv: list[str] | None = None) -> int:
    try:
        args = _args(argv)
    except SystemExit:
        return 0
    roster = Path(args.file).resolve()
    try:
        _setup_log(Path(args.log) if args.log else roster.parent / LOG_NAME)
    except OSError:
        return 0
    try:
        text = roster.read_text(encoding="utf-8")
        data = json.loads(text)
        if not isinstance(data, dict):
            raise TypeError("roster is not a JSON object")
        topic = args.topic or build_topic(args.prefix, None)
        publish(
            text,
            topic,
            host=args.host,
            port=args.port,
            username=args.username,
            password=args.password,
            tls=args.tls,
        )
        _LOGGER.info("published %d stations to %s on %s", len(data), topic, args.host)
    except Exception as err:  # noqa: BLE001 - never let GridTracker see a failure
        _LOGGER.error("%s: %s", roster, err)
    finally:
        for handler in _LOGGER.handlers:
            handler.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
