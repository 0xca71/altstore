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
- `scripts/validate_source.py` checks the generated document against the current AltStore Classic source keys before publishing it.
- GitHub Pages serves only the generated `source.json`. IPA files remain public Release assets in their app repositories.

An app is omitted until it has a public Release containing the configured IPA asset. This keeps the source honest and avoids inventing a bundle identifier or permission list.

## Adding another app

Add an entry to `config.json` with the repository, display metadata, icon URL, category, and Release asset pattern. The IPA's bundle identifier, versions, minimum OS, permissions, and hashes are always read from the published IPA. Supported categories are `developer`, `entertainment`, `games`, `lifestyle`, `other`, `photo-video`, `social`, and `utilities`.

The source workflow runs every six hours and can also be started with **Run workflow**. App repositories may optionally send a `repository_dispatch` event named `app-released` after publishing a Release.

## Photos app release workflow

`0xca71/photos-app` already has a working unsigned IPA build. Its release workflow reuses that build on a GitHub-hosted macOS runner, creates a public Release asset named `Photos.ipa`, and optionally sends `app-released` to this repository.

To enable the immediate trigger, add an `ALTSTORE_DISPATCH_TOKEN` secret to `0xca71/photos-app`. Use a fine-grained token limited to this repository with the minimum repository contents permission required to create a repository dispatch event. The scheduled sync remains the fallback when the secret is absent.

When changing the app version, update `MARKETING_VERSION` and `CURRENT_PROJECT_VERSION` in `0xca71/photos-app/project.yml`, then push a `v*` tag or run the release workflow with a tag input. The source always trusts the values inside the IPA rather than the tag name.

## Local checks

```sh
python3 scripts/validate_source.py source.json
```

The generator needs network access to public GitHub Releases and is intended to run in GitHub Actions.
