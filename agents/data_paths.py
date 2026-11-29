import json
import os
import pathlib

DATA_DIR = pathlib.Path(os.environ.get("DATA_DIR", pathlib.Path(__file__).resolve().parent.parent / "data" / "generated"))


def load(name: str) -> dict:
    return json.loads((DATA_DIR / f"{name}.json").read_text(encoding="utf-8"))
