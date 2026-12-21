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
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

import paho.mqtt.client as mqtt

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
    """Publish once, retained, QoS 1, giving up after `timeout` seconds; raises on failure."""
    socket.setdefaulttimeout(timeout)
    chatter = io.StringIO()  # paho may print; keep the console silent
    connected = threading.Event()
    with contextlib.redirect_stdout(chatter), contextlib.redirect_stderr(chatter):
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        client.on_connect = lambda *args: connected.set()
        if username:
            client.username_pw_set(username, password)
        if tls:
            client.tls_set(tls_version=ssl.PROTOCOL_TLS_CLIENT)
        try:
            client.connect(host, port, keepalive=10)
            client.loop_start()
            if not connected.wait(timeout):
                raise TimeoutError(f"no answer from {host}:{port} within {timeout} s")
            info = client.publish(topic, payload, qos=1, retain=True)
            info.wait_for_publish(timeout)
            if not info.is_published():
                raise TimeoutError(f"{host}:{port} did not confirm the publish")
        finally:
            client.disconnect()
            client.loop_stop()
            if text := chatter.getvalue().strip():
                _LOGGER.info("paho: %s", text)


def _args(argv: list[str] | None) -> argparse.Namespace:
    env = os.environ
    parser = argparse.ArgumentParser(prog="gridtracker-publish", add_help=True)
    parser.add_argument("--file", default="cr-alert.json")
    parser.add_argument("--host", default=env.get("MQTT_HOST", "localhost"))
    try:
        default_port = int(env.get("MQTT_PORT", "1883"))
    except ValueError:
        raise ValueError(f"MQTT_PORT is not a number: {env['MQTT_PORT']!r}") from None
    parser.add_argument("--port", type=int, default=default_port)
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
    logging.raiseExceptions = False  # a logging failure must never reach the console
    problem = io.StringIO()
    try:
        with contextlib.redirect_stdout(problem), contextlib.redirect_stderr(problem):
            args = _args(argv)
    except (SystemExit, Exception) as err:  # noqa: BLE001 - bad flags or environment
        try:
            _setup_log(Path(LOG_NAME).resolve())
            _LOGGER.error("bad arguments: %s %s", problem.getvalue().strip(), err or "")
        except OSError:
            pass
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
