# Vidyum 1.4.12

Published on 26 December 2026 (UTC) as the [latest stable release](https://github.com/m4xenn/Vidyum/releases/tag/v1.4.12). The tag points to `4be9aef06c226e49e0778a7a476561834c2671fb`.

- The installer used for testing matched the public download byte for byte. Size was 45,464,826 bytes. SHA-256 was `5e85f70e674e15014cab3edcfbe4fa03b8b9f7772557c88bb5cf8837fe79db5b`.
- The updater offered 1.4.12 to 1.4.11 and reported 1.4.12 as current. Release notes were available.
- 164 Python tests and 30 JavaScript test files passed before publication. Local fixtures covered downloads, conversion and resuming across versions. Isolated clean installation and upgrade checks covered application files and preserved user data.
- Three checks were deferred. These cover full installation and legacy scope migration on a separate Windows system, physical removable storage loss, and the original YouTube incident. A temporary drive mapping and simulated access errors were tested locally.

[Release notes](RELEASE_NOTES_1.4.12.md)
