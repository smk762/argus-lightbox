"""EXIF extraction for the metadata panel.

GPS is **never** emitted: the index is published as a static site, and a photo's
location is not something a caption demo should leak. Everything else is
normalised into display-ready fields; absent tags are simply omitted.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

from PIL import Image

_EXIF_IFD = 0x8769
_MAKE, _MODEL, _SOFTWARE, _DATETIME = 0x010F, 0x0110, 0x0131, 0x0132
_EXPOSURE, _FNUMBER, _ISO, _DATETIME_ORIGINAL = 0x829A, 0x829D, 0x8827, 0x9003
_FOCAL, _FOCAL_35MM, _LENS_MODEL = 0x920A, 0xA405, 0xA434


def _num(value: Any) -> float | None:
    """A finite float, or None. A RATIONAL with a zero denominator reads as NaN or inf, which JSON can't carry."""
    try:
        number = float(value)
    except (TypeError, ValueError, ZeroDivisionError, OverflowError):  # OverflowError: an int too big for a float
        return None
    return number if math.isfinite(number) else None


def _clean(value: Any) -> str | None:
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    if not isinstance(value, str):
        return None
    value = value.strip("\x00 ").strip()
    return value or None


def _shutter(seconds: float) -> str:
    if not math.isfinite(seconds) or seconds <= 0:
        return ""
    if seconds >= 1:
        return f"{seconds:g}s"
    # 1/N only where N is (close to) whole; 0.8s and 0.6s are not 1/1 and 1/2.
    reciprocal = 1 / seconds
    if not math.isfinite(reciprocal):
        return ""  # a denormal exposure: no camera records one, and 1/inf has no label
    if seconds <= 0.3 or abs(reciprocal - round(reciprocal)) < 0.05:
        return f"1/{round(reciprocal)}s"
    return f"{seconds:g}s"


def _taken_at(raw: str | None) -> str | None:
    if not raw:
        return None
    try:
        return datetime.strptime(raw, "%Y:%m:%d %H:%M:%S").isoformat()
    except ValueError:
        return None


def read_exif(img: Image.Image) -> dict[str, Any]:
    """Return display-ready EXIF fields for *img* (GPS deliberately excluded)."""
    exif = img.getexif()
    sub = exif.get_ifd(_EXIF_IFD)
    out: dict[str, Any] = {}

    make, model = _clean(exif.get(_MAKE)), _clean(exif.get(_MODEL))
    if model and make and not model.lower().startswith(make.lower().split()[0]):
        out["camera"] = f"{make} {model}"
    elif model or make:
        out["camera"] = model or make
    if lens := _clean(sub.get(_LENS_MODEL)):
        out["lens"] = lens
    if (focal := _num(sub.get(_FOCAL))) is not None and focal > 0:
        out["focal_length_mm"] = round(focal, 1)
    if (focal35 := _num(sub.get(_FOCAL_35MM))) is not None and focal35 > 0:
        out["focal_length_35mm"] = int(focal35)
    if (fnum := _num(sub.get(_FNUMBER))) is not None and fnum > 0:
        out["aperture"] = round(fnum, 1)
    if (exposure := _num(sub.get(_EXPOSURE))) is not None and exposure > 0:
        out["exposure_s"] = exposure
        # The label comes from the recorded value itself: rounding it to a fraction over at most 8000 first
        # turned 1/32000 s into 0 (an empty label) and 1/12800 s into 1/8000 s.
        if shutter := _shutter(exposure):
            out["shutter"] = shutter
    iso = sub.get(_ISO)
    if isinstance(iso, tuple):
        iso = iso[0] if iso else None
    if (iso_num := _num(iso)) is not None and iso_num > 0:
        out["iso"] = int(iso_num)
    if taken := _taken_at(_clean(sub.get(_DATETIME_ORIGINAL)) or _clean(exif.get(_DATETIME))):
        out["taken_at"] = taken
    if software := _clean(exif.get(_SOFTWARE)):
        out["software"] = software
    return out
