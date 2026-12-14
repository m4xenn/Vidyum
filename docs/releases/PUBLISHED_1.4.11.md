# Vidyum 1.4.11

Published on 14 December 2026 as the latest stable [GitHub patch release](https://github.com/m4xenn/Vidyum/releases/tag/v1.4.11). This patch fixes the first-launch release notes dialog introduced in v1.4.10.

- The source tag points to `b4aa1155a00e7863b0e78a17b72772bb83f29758`.
- The local installer, GitHub asset and public download matched at 45,689,749 bytes and SHA-256 `a4944aa38d7732c34a69e7063df65e9d1607856ec1624145fb27851a0fdb7869`. The exact installer matched 573 application files, the fixed interface template and the Windows update script.
- An isolated Windows installation upgraded from v1.4.10 to v1.4.11. Settings and queue storage were preserved. Chromium verified that the packaged app shows a single **Continue** button in the installed release notes dialog, and that acknowledgement persists after reload. Setup rejected a second installation of the same version.
- 31 Python tests covered the updater and local media downloads and conversion. The JavaScript update tests and focused Chromium test covered both the installed notes and a new update offer. The original v1.4.10 updater detected the public v1.4.11 patch, and v1.4.11 reported itself up to date.

[Release notes](RELEASE_NOTES_1.4.11.md)
