# 0xca71 Apps AltStore source

This repository publishes an AltStore Classic source for public, **unsigned** IPA files built by the configured app repositories. AltStore signs an IPA for the installing user's Apple account. This project does not use TestFlight, Apple distribution certificates, or a private download server.

## Add the source

In AltStore Classic, add:

```text
https://0xca71.github.io/altstore/source.json
```

The same file is available from the repository's raw content URL:

```text
https://raw.githubusercontent.com/0xca71/altstore/main/source.json
```

## How it works

- `config.json` is the registry for any number of public app repositories.
- The scheduled, manual, and `repository_dispatch` workflow reads public GitHub Releases.
- Each matching IPA is downloaded temporarily and its `Info.plist`, privacy usage descriptions, embedded provisioning entitlements, version, minimum OS, byte size, and SHA-256 are read from the archive.
- `scripts/validate_source.py` checks the generated fields against the [official AltStore Classic source format](https://faq.altstore.io/developers/make-a-source) before publishing.
- GitHub Pages serves only the generated `source.json`. IPA files are public Release assets in the repositories listed in config.json.

An app is omitted until it has a public Release containing the configured IPA asset. This keeps the source honest and avoids inventing a bundle identifier or permission list.

## Adding another app

Add an entry to `config.json` with the repository, display metadata, icon URL, category, and Release asset pattern. The IPA's bundle identifier, versions, minimum OS, permissions, and hashes are always read from the published IPA. Supported categories are `developer`, `entertainment`, `games`, `lifestyle`, `other`, `photo-video`, `social`, and `utilities`.

The source workflow runs at 00:17 and 12:17 UTC as a fallback. It also accepts **Run workflow** and `repository_dispatch` (`app-released`).

## HJMusic releases

The HJMusic code repository is private. Publish the unsigned build as `HJMusic-unsigned.ipa` on a new Release in `0xca71/altstore` with a unique tag such as `hjmusic-1.0-1`. Run **Sync AltStore source** to publish immediately or wait for the scheduled sync. Bump the app version or build number for updates.

## Photos app release workflow

Run **Build unsigned IPA** on any branch of `0xca71/photos-app`. A successful build triggers the publisher on `main`: it publishes that run's existing `Photos.ipa` as an immutable per-build URL, then starts this repository's `sync.yml` immediately. Failed or cancelled builds don't publish. Refresh AltStore after Pages deployment; GitHub's CDN may briefly serve the previous JSON.

For immediate sync, create a fine-grained token limited to `0xca71/altstore`, with **Actions: read and write** (no Contents write). Store it as `ALTSTORE_DISPATCH_TOKEN` in the `altstore-notify` environment of `0xca71/photos-app`; restrict that environment to the `main` branch. The token is used only by the notification job, never the IPA build. If it expires or is missing, the release remains available, notification fails visibly, and the scheduled sync still picks it up.

Photos lists the most recently published IPA, even if a branch reuses the same version and build number. Its download URL changes per build. For an update notification on already-installed devices, change `CFBundleVersion` or `CFBundleShortVersionString` in the build; [AltStore compares these values, not release dates](https://faq.altstore.io/developers/updating-apps).

## Local checks

```sh
python3 scripts/validate_source.py source.json
```

The generator needs network access to public GitHub Releases and is intended to run in GitHub Actions.
