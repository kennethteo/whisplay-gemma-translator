import importlib.util
import json
import time
from pathlib import Path

GPIO_PATH = Path(__file__).resolve().parents[2] / "deploy" / "whisplay_plus_gpio.py"
spec = importlib.util.spec_from_file_location("whisplay_plus_gpio", GPIO_PATH)
gpio = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gpio)


def write(path, payload):
    path.write_text(json.dumps(payload) if not isinstance(payload, str) else payload)


def test_fresh_pending_is_true(tmp_path):
    f = tmp_path / "s.json"
    now = time.time()
    write(f, {"pending": True, "count": 1, "updatedAt": now - 10})
    assert gpio.reminder_pending(f, now) is True


def test_not_pending_is_false(tmp_path):
    f = tmp_path / "s.json"
    now = time.time()
    write(f, {"pending": False, "count": 0, "updatedAt": now})
    assert gpio.reminder_pending(f, now) is False


def test_stale_is_false(tmp_path):
    f = tmp_path / "s.json"
    now = time.time()
    write(f, {"pending": True, "count": 1, "updatedAt": now - 200})
    assert gpio.reminder_pending(f, now) is False


def test_missing_file_is_false(tmp_path):
    assert gpio.reminder_pending(tmp_path / "nope.json", time.time()) is False


def test_invalid_json_is_false(tmp_path):
    f = tmp_path / "s.json"
    write(f, "{not json")
    assert gpio.reminder_pending(f, time.time()) is False
