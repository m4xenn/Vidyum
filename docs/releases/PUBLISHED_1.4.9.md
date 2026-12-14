# Vidyum 1.4.9

Published on 14 December 2026 as the latest stable [GitHub release](https://github.com/m4xenn/Vidyum/releases/tag/v1.4.9).

- The existing GitHub repository was renamed to `m4xenn/Vidyum`. The previous v1.4.8 release URL redirects to its new location. The source tag points to `3fc762f74a52b99623d59ed608fb077201c374f6`.
- The public Windows installer is `VideoDownloaderPro_Setup.exe` (45,669,227 bytes). The local installer, GitHub asset and public download shared SHA-256 `e46258924326cdae735d4905e622b9133e220ebd0ae9ec1ad270bddfc1285531`.
- The original v1.4.8 update checker returned an error after the repository rename. For the transition, download and run the v1.4.9 installer from GitHub. The Vidyum update checker retrieved the new release notes and reported v1.4.9 up to date.
- 633 Python tests and 28 JavaScript test files passed. A 50-file local queue completed with validated audio and video and restored its history after restart. The packaged Windows app produced MP4, MP3, M4A, WAV and Opus outputs.
- An isolated Windows Inno Setup fixture passed a clean install, upgrade from the v1.4.8 payload, same-version and downgrade checks, and uninstall. The display name and shortcuts changed to Vidyum. Settings, language, history, drafts and a paused job survived. All 572 installed payload files matched the distributable. The fixture used a separate installer identity and profile.
- The packaged app matched 76 compiled modules, the main entry point and 134 bundled assets. Verification reports are retained locally under `releases/v1.4.9`, `build/release-1.4.9-checks` and `build/installer-acceptance-1.4.9`.

[Release notes](RELEASE_NOTES_1.4.9.md)
