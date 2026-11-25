import json
from pathlib import Path

OUTPUT_DIR = Path("outputs")


def extract_json(raw):
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end == -1:
        raise json.JSONDecodeError("No JSON object found", raw, 0)
    return json.loads(raw[start:end + 1])


def output_path(name):
    OUTPUT_DIR.mkdir(exist_ok=True)
    return OUTPUT_DIR / name
