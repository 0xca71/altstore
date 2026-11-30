#!/usr/bin/env python3
"""Build source.json from public GitHub Releases and IPA metadata.

Only the Python standard library is used so the workflow can run on a clean
GitHub-hosted runner. IPA files are downloaded temporarily, inspected, and
removed before the source is written.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import hashlib
import io
import json
import os
import plistlib
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any


GITHUB_API = "https://api.github.com"
USER_AGENT = "0xca71-altstore-source/1.0"
MAX_IPA_BYTES = 1_500_000_000
PRIVACY_SUFFIX = "UsageDescription"
ALTSTORE_IMPLICIT_ENTITLEMENTS = {
    "application-identifier",
    "com.apple.developer.team-identifier",
    "com.app.developer.team-identifier",
}


class GenerationError(RuntimeError):
    pass


def github_request(url: str, token: str | None) -> Any:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": USER_AGENT,
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise GenerationError(f"GitHub API request failed ({exc.code}) for {url}: {body[:400]}") from exc
    except urllib.error.URLError as exc:
        raise GenerationError(f"GitHub API request failed for {url}: {exc.reason}") from exc


def github_releases(repo: str, token: str | None) -> list[dict[str, Any]]:
    releases: list[dict[str, Any]] = []
    for page in range(1, 11):
        query = urllib.parse.urlencode({"per_page": 100, "page": page})
        page_releases = github_request(f"{GITHUB_API}/repos/{repo}/releases?{query}", token)
        if not isinstance(page_releases, list):
            raise GenerationError(f"GitHub returned an invalid releases response for {repo}")
        releases.extend(page_releases)
        if len(page_releases) < 100:
            break
    return releases


def download_ipa(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            data = response.read(MAX_IPA_BYTES + 1)
    except urllib.error.URLError as exc:
        raise GenerationError(f"unable to download IPA {url}: {exc.reason}") from exc
    if len(data) > MAX_IPA_BYTES:
        raise GenerationError(f"IPA is larger than the {MAX_IPA_BYTES} byte safety limit: {url}")
    if not data:
        raise GenerationError(f"downloaded an empty IPA: {url}")
    return data


def parse_plist(data: bytes, label: str) -> dict[str, Any]:
    try:
        value = plistlib.loads(data)
    except Exception as exc:  # plistlib raises several concrete exception types
        raise GenerationError(f"unable to parse {label} as a property list: {exc}") from exc
    if not isinstance(value, dict):
        raise GenerationError(f"{label} is not a property-list dictionary")
    return value


def extract_embedded_profile(data: bytes) -> dict[str, Any] | None:
    """Decode a provisioning profile without assuming the runner is macOS."""
    try:
        result = subprocess.run(
            ["openssl", "smime", "-inform", "der", "-verify", "-noverify"],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    output = result.stdout
    for marker in (b"<?xml", b"<plist", b"bplist"):
        start = output.find(marker)
        if start >= 0:
            try:
                return parse_plist(output[start:], "embedded.mobileprovision")
            except GenerationError:
                return None
    return None


def ipa_metadata(data: bytes) -> dict[str, Any]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise GenerationError(f"downloaded IPA is not a valid ZIP archive: {exc}") from exc

    names = archive.namelist()
    app_info_paths = sorted(
        name
        for name in names
        if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", name)
    )
    if len(app_info_paths) != 1:
        raise GenerationError(
            "IPA must contain exactly one main Payload/*.app/Info.plist, "
            f"found {len(app_info_paths)}"
        )
    main_info = parse_plist(archive.read(app_info_paths[0]), app_info_paths[0])
    bundle_id = main_info.get("CFBundleIdentifier")
    short_version = main_info.get("CFBundleShortVersionString")
    build_version = main_info.get("CFBundleVersion")
    if not all(isinstance(value, str) and value.strip() for value in (bundle_id, short_version, build_version)):
        raise GenerationError(
            f"{app_info_paths[0]} must define non-empty CFBundleIdentifier, "
            "CFBundleShortVersionString, and CFBundleVersion"
        )

    privacy: dict[str, str] = {}
    entitlements: set[str] = set()
    info_paths = sorted(
        name for name in names if name.startswith("Payload/") and name.endswith("/Info.plist")
    )
    for info_path in info_paths:
        info = parse_plist(archive.read(info_path), info_path)
        for key, value in info.items():
            if key.endswith(PRIVACY_SUFFIX) and isinstance(value, str) and value.strip():
                existing = privacy.get(key)
                if existing is not None and existing != value:
                    raise GenerationError(f"conflicting privacy descriptions for {key}")
                privacy[key] = value

    for profile_path in names:
        if not profile_path.endswith("/embedded.mobileprovision"):
            continue
        profile = extract_embedded_profile(archive.read(profile_path))
        profile_entitlements = profile.get("Entitlements") if profile else None
        if isinstance(profile_entitlements, dict):
            entitlements.update(
                str(key)
                for key in profile_entitlements
                if str(key) not in ALTSTORE_IMPLICIT_ENTITLEMENTS
            )

    result: dict[str, Any] = {
        "bundleIdentifier": bundle_id,
        "version": short_version,
        "buildVersion": build_version,
        "appPermissions": {
            "entitlements": sorted(entitlements),
            "privacy": dict(sorted(privacy.items())),
        },
    }
    minimum_os = main_info.get("MinimumOSVersion")
    if isinstance(minimum_os, str) and minimum_os.strip():
        result["minOSVersion"] = minimum_os
    display_name = main_info.get("CFBundleDisplayName") or main_info.get("CFBundleName")
    if isinstance(display_name, str) and display_name.strip():
        result["displayName"] = display_name
    return result


def release_date(release: dict[str, Any]) -> str:
    value = release.get("published_at") or release.get("created_at")
    if not isinstance(value, str) or not value:
        return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return value


def release_notes(release: dict[str, Any]) -> str | None:
    body = release.get("body")
    if not isinstance(body, str):
        return None
    body = body.strip()
    return body or None


def release_asset(release: dict[str, Any], pattern: str) -> dict[str, Any] | None:
    assets = release.get("assets")
    if not isinstance(assets, list):
        return None
    candidates = [
        asset
        for asset in assets
        if isinstance(asset, dict)
        and isinstance(asset.get("name"), str)
        and fnmatch.fnmatchcase(asset["name"], pattern)
        and isinstance(asset.get("browser_download_url"), str)
    ]
    return sorted(candidates, key=lambda asset: asset["name"])[0] if candidates else None


def app_from_config(config: dict[str, Any], token: str | None) -> dict[str, Any] | None:
    repo = config.get("repo")
    if not isinstance(repo, str) or not re.fullmatch(r"[^/]+/[^/]+", repo):
        raise GenerationError("each app config must contain a repo in owner/name form")
    for key in ("name", "developerName", "subtitle", "localizedDescription", "iconURL"):
        if not isinstance(config.get(key), str) or not config[key].strip():
            raise GenerationError(f"{repo} config is missing {key}")
    icon_url = config["iconURL"]
    parsed_icon = urllib.parse.urlparse(icon_url)
    if parsed_icon.scheme not in {"http", "https"} or not parsed_icon.netloc:
        raise GenerationError(f"{repo} config iconURL must be an http(s) URL")
    pattern = config.get("assetPattern", "*.ipa")
    if not isinstance(pattern, str) or not pattern:
        raise GenerationError(f"{repo} config assetPattern must be a non-empty string")
    include_prereleases = bool(config.get("includePrereleases", False))
    max_versions = config.get("maxVersions", 10)
    if not isinstance(max_versions, int) or max_versions <= 0:
        raise GenerationError(f"{repo} config maxVersions must be a positive integer")

    versions: list[dict[str, Any]] = []
    bundle_id: str | None = None
    permissions: dict[str, Any] | None = None
    # Release listing order need not match publication order (e.g. an old branch).
    releases = sorted(github_releases(repo, token),
                      key=lambda r: (r.get("published_at") or "", r["id"]), reverse=True)
    for release in releases:
        if release.get("draft") or (release.get("prerelease") and not include_prereleases):
            continue
        asset = release_asset(release, pattern)
        if asset is None:
            continue
        asset_url = asset["browser_download_url"]
        ipa_bytes = download_ipa(asset_url)
        metadata = ipa_metadata(ipa_bytes)
        if bundle_id is None:
            bundle_id = metadata["bundleIdentifier"]
        elif bundle_id != metadata["bundleIdentifier"]:
            raise GenerationError(
                f"{repo} published different bundle identifiers: {bundle_id} and {metadata['bundleIdentifier']}"
            )
        if permissions is None:
            permissions = metadata["appPermissions"]
        elif permissions != metadata["appPermissions"]:
            print(
                f"warning: {repo} permissions changed in release {release.get('tag_name', '?')}",
                file=sys.stderr,
            )

        version: dict[str, Any] = {
            "version": metadata["version"],
            "buildVersion": metadata["buildVersion"],
            "date": release_date(release),
            "downloadURL": asset_url,
            "size": len(ipa_bytes),
            "sha256": hashlib.sha256(ipa_bytes).hexdigest(),
        }
        notes = release_notes(release)
        if notes:
            version["localizedDescription"] = notes
        if metadata.get("minOSVersion"):
            version["minOSVersion"] = metadata["minOSVersion"]
        versions.append(version)
        if len(versions) >= max_versions:
            break

    if not versions or bundle_id is None or permissions is None:
        print(f"info: no public IPA release found for {repo}; omitting it from source", file=sys.stderr)
        return None

    app: dict[str, Any] = {
        "name": config["name"],
        "bundleIdentifier": bundle_id,
        "developerName": config["developerName"],
        "subtitle": config["subtitle"],
        "localizedDescription": config["localizedDescription"],
        "iconURL": icon_url,
        "category": config.get("category", "other"),
        "versions": versions,
        "appPermissions": permissions,
    }
    return app


def generate(config_path: Path, output_path: Path, token: str | None) -> None:
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise GenerationError(f"unable to read config {config_path}: {exc}") from exc
    if not isinstance(config, dict) or not isinstance(config.get("source"), dict):
        raise GenerationError("config must contain a source object")
    app_configs = config.get("apps")
    if not isinstance(app_configs, list):
        raise GenerationError("config must contain an apps array")

    source = dict(config["source"])
    source["apps"] = []
    source["news"] = []
    for app_config in app_configs:
        if not isinstance(app_config, dict):
            raise GenerationError("each apps entry must be an object")
        app = app_from_config(app_config, token)
        if app is not None:
            source["apps"].append(app)
    output_path.write_text(json.dumps(source, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=Path("config.json"))
    parser.add_argument("--output", type=Path, default=Path("source.json"))
    args = parser.parse_args()
    try:
        generate(args.config, args.output, os.environ.get("GITHUB_TOKEN"))
    except GenerationError as exc:
        print(f"source generation failed: {exc}", file=sys.stderr)
        return 1
    print(f"generated {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
