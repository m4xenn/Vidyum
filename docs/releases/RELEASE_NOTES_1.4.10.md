# Vidyum 1.4.10

- Vidyum checks for updates at launch and every five minutes while open. You choose when to install. Active downloads must finish before the app restarts.
- With a current-user Windows installation, Vidyum can install eligible updates in the background when the app is closed. Windows checks at sign-in and every 30 minutes during your session. You can turn off background installation in Settings.
- After a successful update, Vidyum shows the release notes once. The installed version is excluded from future update offers.

## Upgrading from 1.4.9

Use **Check app updates** in Vidyum Settings, download the update, and start installation. The installer switches the old all-users installation to a current-user installation so future updates can run in the background. Windows may ask once for administrator approval to remove the old installation from its standard Program Files location. If you decline, your new current-user installation can still receive automatic updates. Saved settings, history, queued jobs and download files stay in your profile or selected folders.

For a manual install, use `VideoDownloaderPro_Setup.exe` from this release. The `/ALLUSERS` option preserves the shared installation mode and its interactive update flow.
