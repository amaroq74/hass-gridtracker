import json
import socket

import pytest
from gridtracker_publish import cli

ROSTER = {"K1ABC": {"band": "20m", "cqz": "05", "callFlags": {}}}


@pytest.fixture
def calls(monkeypatch):
    sent = []

    def fake_publish(payload, topic, **kwargs):
        sent.append({"payload": payload, "topic": topic, **kwargs})

    monkeypatch.setattr(cli, "publish", fake_publish)
    for var in ("MQTT_HOST", "MQTT_PORT", "MQTT_USERNAME", "MQTT_PASSWORD", "MQTT_TLS"):
        monkeypatch.delenv(var, raising=False)
    return sent


@pytest.fixture
def roster_file(tmp_path):
    path = tmp_path / "cr-alert.json"
    path.write_text(json.dumps(ROSTER))
    return path


def test_build_topic():
    assert (
        cli.build_topic("gridtracker", "office.example.net")
        == "gridtracker/office/roster"
    )
    assert (
        cli.build_topic("gt", None) == f"gt/{socket.gethostname().split('.')[0]}/roster"
    )


def test_publishes_file_unchanged(calls, roster_file, capsys):
    assert cli.main(["--file", str(roster_file)]) == 0
    assert len(calls) == 1
    call = calls[0]
    assert call["payload"] == roster_file.read_text()
    assert call["topic"] == cli.build_topic("gridtracker", None)
    assert call["host"] == "localhost" and call["port"] == 1883 and call["tls"] is False
    out = capsys.readouterr()
    assert out.out == "" and out.err == ""


def test_default_file_is_current_directory(calls, roster_file, monkeypatch):
    monkeypatch.chdir(roster_file.parent)
    assert cli.main([]) == 0
    assert calls[0]["payload"] == roster_file.read_text()


def test_topic_override_and_env(calls, roster_file, monkeypatch):
    monkeypatch.setenv("MQTT_HOST", "broker")
    monkeypatch.setenv("MQTT_PORT", "1884")
    monkeypatch.setenv("MQTT_USERNAME", "u")
    monkeypatch.setenv("MQTT_PASSWORD", "p")
    monkeypatch.setenv("MQTT_TLS", "true")
    assert cli.main(["--file", str(roster_file), "--topic", "x/y"]) == 0
    call = calls[0]
    assert (call["topic"], call["host"], call["port"]) == ("x/y", "broker", 1884)
    assert (call["username"], call["password"], call["tls"]) == ("u", "p", True)


def test_flags_override_env(calls, roster_file, monkeypatch):
    monkeypatch.setenv("MQTT_HOST", "broker")
    assert (
        cli.main(["--file", str(roster_file), "--host", "10.0.0.1", "--prefix", "gt"])
        == 0
    )
    assert calls[0]["host"] == "10.0.0.1"
    assert calls[0]["topic"].startswith("gt/")


@pytest.mark.parametrize("content", ["[]", "not json", "null"])
def test_invalid_json_not_published(calls, tmp_path, content, capsys):
    path = tmp_path / "cr-alert.json"
    path.write_text(content)
    assert cli.main(["--file", str(path)]) == 0
    assert calls == []
    assert "ERROR" in (tmp_path / "gridtracker-publish.log").read_text()
    assert capsys.readouterr() == ("", "")


def test_missing_file_returns_zero(calls, tmp_path, capsys):
    assert cli.main(["--file", str(tmp_path / "nope.json")]) == 0
    assert calls == []
    assert "ERROR" in (tmp_path / "gridtracker-publish.log").read_text()
    assert capsys.readouterr() == ("", "")


def test_publish_error_logged_returns_zero(monkeypatch, roster_file, capsys):
    def boom(*args, **kwargs):
        raise OSError("connection refused")

    monkeypatch.setattr(cli, "publish", boom)
    assert cli.main(["--file", str(roster_file)]) == 0
    log = (roster_file.parent / "gridtracker-publish.log").read_text()
    assert "connection refused" in log
    assert capsys.readouterr() == ("", "")


def test_success_is_logged(calls, roster_file):
    cli.main(["--file", str(roster_file)])
    assert (
        "published 1 stations"
        in (roster_file.parent / "gridtracker-publish.log").read_text()
    )


def test_log_rotates(calls, roster_file):
    log = roster_file.parent / "gridtracker-publish.log"
    log.write_text("x" * 1_100_000)
    cli.main(["--file", str(roster_file)])
    assert (roster_file.parent / "gridtracker-publish.log.1").exists()
    assert log.stat().st_size < 1_000_000


def test_library_output_is_captured_not_printed(monkeypatch, roster_file, capsys):
    """paho prints to stdout on disconnect; that must go to the log, not the console."""
    import paho.mqtt.client

    class ChattyClient:
        def __init__(self, *args, **kwargs):
            self.on_connect = None

        def connect(self, *args, **kwargs):
            self.on_connect(self, None, None, 0, None)

        def publish(self, *args, **kwargs):
            class Info:
                def wait_for_publish(self, timeout=None):
                    pass

                def is_published(self):
                    return True

            return Info()

        def disconnect(self):
            print("Client is not connected. Socket: None)")

        def loop_start(self):
            pass

        def loop_stop(self):
            pass

    monkeypatch.setattr(paho.mqtt.client, "Client", ChattyClient)
    assert cli.main(["--file", str(roster_file)]) == 0
    assert capsys.readouterr() == ("", "")
    log = (roster_file.parent / "gridtracker-publish.log").read_text()
    assert "Client is not connected" in log
    assert "published 1 stations" in log


class _NoAckClient:
    """Connects but never gets a PUBACK (broker dropped the connection mid-publish)."""

    def __init__(self, *args, **kwargs):
        self.calls = []

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.calls.append(name)
            if name == "loop_forever":
                raise AssertionError("loop_forever would block forever")
            if name == "publish":
                return _NoAckInfo()
            return 0

        return record


class _NoAckInfo:
    rc = 0

    def wait_for_publish(self, timeout=None):
        import time

        time.sleep(min(timeout or 0, 0.2))

    def is_published(self):
        return False


def test_publish_gives_up_without_ack(monkeypatch):
    import time

    import paho.mqtt.client

    monkeypatch.setattr(paho.mqtt.client, "Client", _NoAckClient)
    start = time.monotonic()
    with pytest.raises(TimeoutError):
        cli.publish(
            "{}",
            "t",
            host="h",
            port=1883,
            username=None,
            password=None,
            tls=False,
            timeout=0.2,
        )
    assert time.monotonic() - start < 3


def test_bad_flag_is_logged_not_printed(calls, roster_file, monkeypatch, capsys):
    monkeypatch.chdir(roster_file.parent)
    assert cli.main(["--hots", "x"]) == 0
    assert capsys.readouterr() == ("", "")
    assert calls == []
    assert "ERROR" in (roster_file.parent / "gridtracker-publish.log").read_text()


def test_bad_port_env_is_logged_not_raised(calls, roster_file, monkeypatch, capsys):
    monkeypatch.chdir(roster_file.parent)
    monkeypatch.setenv("MQTT_PORT", "abc")
    assert cli.main([]) == 0
    assert capsys.readouterr() == ("", "")
    assert calls == []
    assert "MQTT_PORT" in (roster_file.parent / "gridtracker-publish.log").read_text()
