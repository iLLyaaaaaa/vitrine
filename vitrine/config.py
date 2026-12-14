"""Settings, kept in %APPDATA%\\Vitrine\\config.json.

Every field is validated on load: a missing, unknown or out-of-range value
falls back to (or is clamped into) its default range, and a broken file is
moved aside as config.json.bad so it never stops Vitrine from starting.
Writes go to a temp file first and are then swapped in, so a crash mid-write
cannot leave a half-written config.

Set VITRINE_HOME to use another folder (tests, a second copy).
Start-with-Windows is not stored here: the registry Run value is the truth
(see autostart.py).
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

log = logging.getLogger(__name__)

STYLES = ("gem", "prism", "orbit", "magic", "crystal", "card", "holo")
STYLE_CHOICES = STYLES + ("random",)
SIZES = ("small", "medium", "large")
FPS_CHOICES = (30, 60)
DWELL_MIN, DWELL_MAX, DWELL_STEP = 300, 1500, 100
NAME_SCALES = {"small": 0.8, "medium": 1.0, "large": 1.25}   # file name font size x


def home() -> Path:
    env = os.environ.get("VITRINE_HOME")
    if env:
        return Path(env)
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "Vitrine"


def config_path() -> Path:
    return home() / "config.json"


def log_dir() -> Path:
    return home() / "logs"


@dataclass(frozen=True)
class Config:
    style: str = "gem"          # gem / prism / orbit / magic / crystal / card / holo / random
    fx: int = 100               # effect strength, 0-100 %
    dwell_ms: int = 600         # 300-1500, steps of 100
    size: str = "medium"        # small / medium / large
    fps: int = 60               # 30 / 60
    random_pool: tuple[str, ...] = STYLES
    style_fx: dict[str, int] = field(default_factory=dict)
    style_sizes: dict[str, str] = field(default_factory=dict)
    name_show: bool = True      # print file names on the icon / card
    name_size: str = "medium"   # small / medium / large, see NAME_SCALES
    name_plate: bool = False    # always a soft plate under the name (else only on busy icons)
    language: str = ""          # "zh" / "en"; "" follows the system (i18n.resolve)

    def display_for(self, style: str) -> tuple[int, str]:
        return self.style_fx.get(style, self.fx), self.style_sizes.get(style, self.size)

    def validated(self) -> "Config":
        d = Config()
        style = self.style if self.style in STYLE_CHOICES else d.style
        size = self.size if self.size in SIZES else d.size
        try:
            fps = int(self.fps)
        except (TypeError, ValueError):
            fps = d.fps
        fps = fps if fps in FPS_CHOICES else d.fps
        try:
            fx = max(0, min(100, int(round(float(self.fx)))))
        except (TypeError, ValueError):
            fx = d.fx
        try:
            dwell = int(round(float(self.dwell_ms) / DWELL_STEP)) * DWELL_STEP
            dwell = max(DWELL_MIN, min(DWELL_MAX, dwell))
        except (TypeError, ValueError):
            dwell = d.dwell_ms
        # Accept JSON arrays and normalise them to a stable, unique tuple.
        raw = self.random_pool if isinstance(self.random_pool, (list, tuple)) else ()
        pool = tuple(key for key in STYLES if key in raw) or STYLES
        # Missing or invalid entries inherit the original global settings.
        strengths = {}
        if isinstance(self.style_fx, dict):
            for key, value in self.style_fx.items():
                if key in STYLES:
                    try:
                        strengths[key] = max(0, min(100, round(float(value))))
                    except (TypeError, ValueError, OverflowError):
                        continue
        sizes = self.style_sizes if isinstance(self.style_sizes, dict) else {}
        sizes = {k: v for k, v in sizes.items() if k in STYLES and v in SIZES}
        name_show = self.name_show if isinstance(self.name_show, bool) else d.name_show
        name_size = self.name_size if self.name_size in NAME_SCALES else d.name_size
        name_plate = self.name_plate if isinstance(self.name_plate, bool) else d.name_plate
        language = self.language if self.language in ("", "zh", "en") else d.language
        return Config(style=style, fx=fx, dwell_ms=dwell, size=size, fps=fps,
                      random_pool=pool, style_fx=strengths, style_sizes=sizes,
                      name_show=name_show, name_size=name_size, name_plate=name_plate,
                      language=language)

    def with_(self, **changes) -> "Config":
        return replace(self, **changes).validated()

    @staticmethod
    def from_dict(data: dict) -> "Config":
        known = {k: data[k] for k in Config.__dataclass_fields__ if k in data}
        return Config(**known).validated()


def load(path: Path | None = None) -> Config:
    path = path or config_path()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return Config()
    except OSError as ex:
        log.warning("cannot read %s (%s), using defaults", path, ex)
        return Config()
    try:
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
    except ValueError as ex:
        bad = path.with_suffix(".json.bad")
        log.warning("config %s is broken (%s): moved to %s, using defaults", path, ex, bad.name)
        try:
            os.replace(path, bad)
        except OSError:
            pass
        return Config()
    return Config.from_dict(data)


def save(cfg: Config, path: Path | None = None) -> None:
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(asdict(cfg.validated()), indent=2, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    os.replace(tmp, path)
