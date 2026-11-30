#!/usr/bin/env python3
"""Validate an AltStore Classic source using the current public source keys."""

from __future__ import annotations

import datetime as dt
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse


CATEGORIES = {
    "developer",
    "entertainment",
    "games",
    "lifestyle",
    "other",
    "photo-video",
    "social",
    "utilities",
}
HEX_COLOR = re.compile(r"^#?[0-9a-fA-F]{6}$")
SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")


class ValidationError(ValueError):
    pass


def require_string(value: object, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{path} must be a non-empty string")
    return value


def require_url(value: object, path: str) -> str:
    url = require_string(value, path)
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValidationError(f"{path} must be an http(s) URL")
    return url


def validate_date(value: object, path: str) -> None:
    text = require_string(value, path)
    try:
        dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValidationError(f"{path} must be an ISO 8601 date") from exc


def validate_permissions(value: object, path: str) -> None:
    if not isinstance(value, dict):
        raise ValidationError(f"{path} must be an object")

    entitlements = value.get("entitlements", [])
    if not isinstance(entitlements, list) or any(
        not isinstance(item, str) or not item.strip() for item in entitlements
    ):
        raise ValidationError(f"{path}.entitlements must be an array of strings")
    if len(entitlements) != len(set(entitlements)):
        raise ValidationError(f"{path}.entitlements must not contain duplicates")

    privacy = value.get("privacy", {})
    if not isinstance(privacy, dict):
        raise ValidationError(f"{path}.privacy must be an object")
    for key, description in privacy.items():
        require_string(key, f"{path}.privacy key")
        require_string(description, f"{path}.privacy[{key!r}]")


def validate_version(version: object, path: str) -> tuple[str, str]:
    if not isinstance(version, dict):
        raise ValidationError(f"{path} must be an object")
    app_version = require_string(version.get("version"), f"{path}.version")
    build_version = require_string(version.get("buildVersion"), f"{path}.buildVersion")
    validate_date(version.get("date"), f"{path}.date")
    require_url(version.get("downloadURL"), f"{path}.downloadURL")

    size = version.get("size")
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        raise ValidationError(f"{path}.size must be a positive integer")
    if "sha256" in version and (
        not isinstance(version["sha256"], str) or not SHA256.fullmatch(version["sha256"])
    ):
        raise ValidationError(f"{path}.sha256 must be a 64-character hexadecimal string")
    for key in ("marketingVersion", "minOSVersion", "maxOSVersion", "localizedDescription"):
        if key in version and not isinstance(version[key], str):
            raise ValidationError(f"{path}.{key} must be a string")
    return app_version, build_version


def validate_app(app: object, index: int) -> str:
    path = f"apps[{index}]"
    if not isinstance(app, dict):
        raise ValidationError(f"{path} must be an object")
    for key in (
        "name",
        "bundleIdentifier",
        "developerName",
        "subtitle",
        "localizedDescription",
        "iconURL",
    ):
        require_string(app.get(key), f"{path}.{key}")
    require_url(app.get("iconURL"), f"{path}.iconURL")
    category = app.get("category", "other")
    if category not in CATEGORIES:
        raise ValidationError(f"{path}.category must be one of {sorted(CATEGORIES)}")

    versions = app.get("versions")
    if not isinstance(versions, list):
        raise ValidationError(f"{path}.versions must be an array")
    seen: set[tuple[str, str]] = set()
    for version_index, version in enumerate(versions):
        key = validate_version(version, f"{path}.versions[{version_index}]")
        if key in seen:
            raise ValidationError(f"{path}.versions contains a duplicate version/build pair")
        seen.add(key)
    validate_permissions(app.get("appPermissions", {}), f"{path}.appPermissions")
    return app["bundleIdentifier"]


def validate_source(source: object) -> None:
    if not isinstance(source, dict):
        raise ValidationError("source must be an object")
    for key in ("name", "subtitle", "description", "iconURL"):
        require_string(source.get(key), key)
    require_url(source.get("iconURL"), "iconURL")
    if "website" in source:
        require_url(source["website"], "website")
    if "headerURL" in source:
        require_url(source["headerURL"], "headerURL")
    if "tintColor" in source and not HEX_COLOR.fullmatch(source["tintColor"]):
        raise ValidationError("tintColor must be a six-digit hexadecimal color")

    apps = source.get("apps")
    if not isinstance(apps, list):
        raise ValidationError("apps must be an array")
    bundle_ids = [validate_app(app, index) for index, app in enumerate(apps)]
    if len(bundle_ids) != len(set(bundle_ids)):
        raise ValidationError("apps must not contain duplicate bundle identifiers")

    news = source.get("news")
    if not isinstance(news, list):
        raise ValidationError("news must be an array")


def main() -> int:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "source.json")
    try:
        source = json.loads(path.read_text(encoding="utf-8"))
        validate_source(source)
    except (OSError, json.JSONDecodeError, ValidationError) as exc:
        print(f"source validation failed: {exc}", file=sys.stderr)
        return 1
    print(f"valid AltStore Classic source: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
