# Publishing a release

Repository: https://github.com/m4xenn/Vidyum

## Prepare

1. Use a new stable version in `version.json`. Never replace an already published
   installer with different bytes under the same version.
2. Run the regression checks in [DEVELOPMENT.md](DEVELOPMENT.md), including real
   local download/conversion tests. Keep test data and diagnostics isolated.
3. Build with `python scripts/build_release.py --version X.Y.Z`. The build creates
   the full `dist/YoutubePro/` directory and an Inno Setup installer under
   `releases/vX.Y.Z/`, plus `SHA256SUMS.txt` and `release-info.json`.
4. Test the packaged executable, installation and upgrade. Preserve the installer
   identity. Test both a current-user install and the legacy all-users transition.
5. Commit the corresponding source. Create the release tag from that exact commit.
   Check that user profiles, cookies, local logs and generated media are not staged.

## Publish

1. Create a draft GitHub Release with the matching tag and English release notes.
2. Upload exactly `VideoDownloaderPro_Setup.exe` and `SHA256SUMS.txt` from that
   version's output directory. Preserve the installer's exact filename.
3. Compare GitHub's SHA-256 asset digest and size with `release-info.json`.
4. Publish as a stable release and mark it latest. Do not select prerelease.

The build script does not upload or publish anything. GitHub Releases is the
distribution and update channel; no repository credentials belong in the app.

## Verify after publishing

- The latest-release API returns the expected stable tag and installer digest.
- The tag resolves to the source commit used for the package.
- An older application version is offered the new installer; the current version
  is not incorrectly offered an update.
- Download the public installer and compare its SHA-256 with the local artifact.
- Test installing the update when a suitable older installation is available.
  Active media downloads must block installation. No-network or API errors must
  be displayed as errors rather than a false up-to-date result.

Application updates and yt-dlp/FFmpeg component updates are independent.
SHA-256 checks integrity; the project does not currently add a publisher signature.

## Background application updates

The Vidyum window checks GitHub when it opens and every five minutes while it
is open. A current-user Windows installation registers a limited-privilege
task at logon and every 30 minutes. The task skips an open app and checks the
installer's GitHub asset digest and size before applying an update. On the next
successful launch, the release notes are displayed until acknowledged.
The automatic install option is in Settings, under the Vidyum update card.

The release build uses the Windows .NET Framework C# compiler to produce
`VidyumUpdateHost.exe`. Setup ships this Windows GUI executable and registers
it as the scheduled task action. The host starts PowerShell without a console.
When upgrading an existing installation, setup changes the task action while
preserving its triggers and settings. The installer keeps an existing host
because it can still be running during an automatic upgrade. Update logic
continues to ship in `app-update.ps1`.

Clean installations default to current-user mode. When v1.4.9 launches a
new installer from its update cache, setup installs for the current user,
registers the task, and reopens Vidyum. The previous installation stays in
place until the new one is ready. For the legacy default Program Files
installation, Windows can request one-time approval to run its uninstaller.
If approval is declined or the old installation is in a custom location,
the current-user installation can still receive silent updates. The old
installation stays available. The app data in the profile survives the
transition. The `/ALLUSERS` option keeps the existing machine-wide mode.

## Browser companion upgrades

Keep the manifest key stable and bump the extension version whenever its
assets change. Rename the worker entry file to match the version and update
its manifest path to prevent stale Chromium worker code. The per-user installer runs `YoutubePro.exe --sync-companion`
even in silent mode. The packaged app checks again on launch, including after
an interrupted install. A matching native host registration and prepared
extension folder are required. The check never registers another browser.
The previous host can finish serving an open port while the next connection
uses the new binary.

An already running companion older than 0.4.4 may need a one-time reload
on the browser extensions page. Starting with 0.4.4 an idle companion can
reload once per target version and host digest. Browser permission prompts
remain under user control.

Run `python tests/verify_companion_upgrade.py OLD_APP_DIR NEW_APP_DIR`
with the unpacked 1.4.11 build and the new build (each contains
`_internal`). The test uses temporary profiles, a fake native registration,
real packaged host processes and a separate Playwright Chromium session.
The browser test supplies the native reply through a test port. Check
the installer separately with an isolated identity and a silent upgrade.

## 1.2.14 acceptance

See [RELEASE_ACCEPTANCE_1.2.14.md](../releases/RELEASE_ACCEPTANCE_1.2.14.md). Production
1.2.8 to 1.2.14 upgrade, personal-data preservation, installed payload hashes,
shortcuts and frozen-executable download/conversion checks passed. No clean
Windows VM was used. Local 1.2.13 artifacts are rejected and must not be published.

## 1.3.0 acceptance

See [RELEASE_ACCEPTANCE_1.3.0.md](../releases/RELEASE_ACCEPTANCE_1.3.0.md) for the redesigned workspace, localized guide, preview, packaging and installer validation.

## 1.4.0 acceptance

See [RELEASE_ACCEPTANCE_1.4.0.md](../releases/RELEASE_ACCEPTANCE_1.4.0.md) for browser companion/language synchronization, recovery/lifecycle, streaming/live controls, complete regression and isolated 1.3.0 upgrade evidence.

## 1.4.1 acceptance

See [RELEASE_ACCEPTANCE_1.4.1.md](../releases/RELEASE_ACCEPTANCE_1.4.1.md) for the live audio and telemetry correction, fresh regression, packaged runtime and isolated 1.4.0 upgrade checks.

## 1.4.2 acceptance

See [RELEASE_ACCEPTANCE_1.4.2.md](../releases/RELEASE_ACCEPTANCE_1.4.2.md) for history-to-live recording, rate/status visibility, bounded real-source measurements, final regression, frozen runtime and isolated 1.4.1 upgrade checks.

## 1.4.3 acceptance

See [RELEASE_ACCEPTANCE_1.4.3.md](../releases/RELEASE_ACCEPTANCE_1.4.3.md) and the
[final package report](../testing/ENDURANCE_CANDIDATE_2026-11-05.md) for recovery,
quality preservation, security, the corrected four-hour recording/full decode,
607 Python tests and isolated clean install/upgrade acceptance. Publish the exact
verified `build/endurance-release/candidate` installer; earlier local v1.4.3 files
are superseded. Preserve their local backup when promoting the verified bytes.
