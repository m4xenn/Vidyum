# Vidyum 1.4.10

Published on 14 December 2026 as the latest stable [GitHub release](https://github.com/m4xenn/Vidyum/releases/tag/v1.4.10).

- The source tag points to `1186b4eea1b03cf52af7069b2c8e4c2062062bc0`.
- The local installer, GitHub asset and public download for `VideoDownloaderPro_Setup.exe` matched at 45,684,515 bytes and SHA-256 `75d752eda1b8cd4fb87955cc43fd0bdbb3f9f586b73556039f1d60e91980b257`. Extraction of the exact release installer verified 573 application files and the Windows update script against the build and source.
- On real Windows, an elevated v1.4.9 test installation used the original published application payload. Setup moved it from a machine-wide registry entry to a current-user entry, registered the 30-minute task and reopened Vidyum. The test had its own installer identity, directories, task and example data. Windows elevation removed the legacy test installation. The test preserved settings, history, drafts and a paused job. Both temporary installations were removed afterwards.
- After acknowledgement, release notes stayed dismissed after restart. A second installation of v1.4.10 was rejected. The original v1.4.9 updater retrieved the stable v1.4.10 release. Repeated checks in the packaged v1.4.10 app against the public release returned up to date.
- 636 Python tests and 28 JavaScript test files passed for the application. Related updater checks and the isolated Windows scheduler and foreground restart tests passed. Local acceptance evidence is under `build/release-1.4.10-publication`, `build/v1.4.9-migration-checks` and `build/release-1.4.10-checks`.

[Release notes](RELEASE_NOTES_1.4.10.md)
