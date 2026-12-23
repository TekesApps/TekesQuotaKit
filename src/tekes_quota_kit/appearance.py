"""One non-secret, release-independent preference per console."""
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

from fastapi import HTTPException

THEMES = ("pine", "blue", "plum", "teal", "slate", "indigo", "clay", "rose", "olive")
DEFAULT = "blue"


def valid_theme(value: object) -> bool:
    return isinstance(value, str) and (
        value in THEMES or re.fullmatch(r"#[0-9a-fA-F]{6}", value) is not None
    )


def theme_path() -> Path:
    root = Path(os.environ.get("SKZY_THEME_DIR", Path.home() / ".local/state/skzy/console-themes"))
    return root / "skzy-quota"


def appearance() -> dict:
    try:
        selected = theme_path().read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        selected = DEFAULT
    return {"data": {"theme": selected if valid_theme(selected) else DEFAULT}}


def save_appearance(body: dict) -> dict:
    if set(body) != {"theme"} or not valid_theme(body["theme"]):
        raise HTTPException(422, "请选择一种主题色")
    path = theme_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(body["theme"] + "\n")
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    return {"data": {"theme": body["theme"]}}
