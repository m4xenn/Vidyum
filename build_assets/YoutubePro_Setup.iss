; Version and project root are supplied by scripts/build_release.py.
#ifndef MyAppVersion
  #error Run scripts/build_release.py to supply the version from version.json
#endif
#ifndef ProjectRoot
  #error ProjectRoot is required
#endif
#ifndef VidyumAppId
  #define VidyumAppId "Studio Downloader"
#endif

[Setup]
; Preserve the identity of the original Studio Downloader installer.
AppId={#VidyumAppId}
AppName=Vidyum
AppVersion={#MyAppVersion}
AppPublisher=Salih
DefaultDirName={autopf}\Studio Downloader
DefaultGroupName=Vidyum
UsePreviousGroup=no
OutputDir={#ProjectRoot}\releases\v{#MyAppVersion}
OutputBaseFilename=VideoDownloaderPro_Setup
Compression=lzma2
SolidCompression=yes
SetupIconFile={#ProjectRoot}\build_assets\icon.ico
UninstallDisplayIcon={app}\YoutubePro.exe
CloseApplications=yes
RestartApplications=no
SetupMutex=VideoDownloaderProSetup
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=commandline
WizardStyle=modern
MinVersion=10.0
ArchitecturesAllowed=x64compatible

[Files]
Source: "{#ProjectRoot}\dist\YoutubePro\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#ProjectRoot}\build_assets\app-update.ps1"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Vidyum"; Filename: "{app}\YoutubePro.exe"
Name: "{group}\Vidyum Kaldır"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Vidyum"; Filename: "{app}\YoutubePro.exe"; Tasks: desktopicon

[InstallDelete]
Type: files; Name: "{autoprograms}\Video Downloader Pro\Video Downloader Pro.lnk"
Type: files; Name: "{autoprograms}\Video Downloader Pro\Video Downloader Pro Kaldır.lnk"
Type: files; Name: "{autodesktop}\Video Downloader Pro.lnk"
Type: dirifempty; Name: "{autoprograms}\Video Downloader Pro"

[Tasks]
Name: "desktopicon"; Description: "Masaüstüne kısayol oluştur"; GroupDescription: "Ek Kısayollar:"

[Run]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File ""{app}\app-update.ps1"" Register"; Flags: runhidden; Check: ShouldRegisterUpdateTask
Filename: "{app}\YoutubePro.exe"; Description: "Vidyum'u başlat"; Flags: nowait postinstall skipifsilent runasoriginaluser; Check: ShowLaunchOption

[UninstallRun]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File ""{app}\app-update.ps1"" Unregister"; Flags: runhidden; RunOnceId: "VidyumBackgroundUpdate"; Check: IsPerUserInstall

[Code]
const
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#VidyumAppId}_is1';

var
  LegacyMigration, LegacyFromUpdater: Boolean;
  LegacyDir, LegacyUninstaller: String;

function PostWizardMessage(Window: HWND; Message: Cardinal; WParam, LParam: Longint): Boolean;
  external 'PostMessageW@user32.dll stdcall';

function IsPerUserInstall(): Boolean;
begin
  Result := not IsAdminInstallMode;
end;

function ShouldRegisterUpdateTask(): Boolean;
begin
  Result := IsPerUserInstall and not LegacyMigration and (ExpandConstant('{param:VIDYUMUPDATE|0}') <> '1');
end;

function ShowLaunchOption(): Boolean;
begin
  Result := not LegacyFromUpdater;
end;

procedure CheckInstalledVersion(RootKey: Integer;
  var HighestVersion: Int64; var HighestVersionText: String);
var
  VersionText: String;
  ParsedVersion: Int64;
begin
  if RegQueryStringValue(RootKey, UninstallKey, 'DisplayVersion', VersionText) then
  begin
    if StrToVersion(VersionText, ParsedVersion) then
    begin
      if (HighestVersionText = '') or
        (ComparePackedVersion(ParsedVersion, HighestVersion) > 0) then
      begin
        HighestVersion := ParsedVersion;
        HighestVersionText := VersionText;
      end;
    end;
  end;
end;

function IsCachedUpdate(): Boolean;
var
  Source, DigestDir, Digest: String;
  I: Integer;
begin
  Result := False;
  Source := ExpandConstant('{srcexe}');
  DigestDir := ExtractFileDir(Source);
  Digest := Lowercase(ExtractFileName(DigestDir));
  if (Length(Digest) <> 64) or
    (CompareText(ExtractFileName(Source), 'VideoDownloaderPro_Setup.exe') <> 0) or
    (CompareText(ExtractFileDir(DigestDir), ExpandConstant('{localappdata}\VideoDownloaderPro\updates')) <> 0) then
    Exit;
  for I := 1 to Length(Digest) do
    if Pos(Digest[I], '0123456789abcdef') = 0 then Exit;
  Result := True;
end;

procedure FindLegacyUninstaller(RootKey: Integer; const ProtectedDir: String);
var
  Path, Command, FileName: String;
  I: Integer;
begin
  if not RegQueryStringValue(RootKey, UninstallKey, 'InstallLocation', Path) then Exit;
  Path := RemoveBackslashUnlessRoot(Path);
  if LegacyDir = '' then LegacyDir := Path;
  { Elevate only the registered Inno uninstaller at the protected default location. }
  if (CompareText(Path, ProtectedDir) <> 0) or
    not RegQueryStringValue(RootKey, UninstallKey, 'UninstallString', Command) then Exit;
  FileName := Lowercase(ExtractFileName(Copy(Command, 2, Length(Command) - 2)));
  if (Length(FileName) <> 12) or (Copy(FileName, 1, 5) <> 'unins') or
    (Copy(FileName, 9, 4) <> '.exe') then Exit;
  for I := 6 to 8 do
    if Pos(FileName[I], '0123456789') = 0 then Exit;
  if (CompareText(Command, '"' + AddBackslash(Path) + FileName + '"') = 0) and
    FileExists(AddBackslash(Path) + FileName) then LegacyUninstaller := AddBackslash(Path) + FileName;
end;

function InitializeSetup(): Boolean;
var
  InstalledVersion, SetupVersion, MachineVersion: Int64;
  InstalledVersionText, MachineVersionText: String;
  Comparison: Integer;
begin
  Result := False;
  InstalledVersion := 0;
  InstalledVersionText := '';
  MachineVersion := 0;
  MachineVersionText := '';
  CheckInstalledVersion(HKLM32, MachineVersion, MachineVersionText);
  CheckInstalledVersion(HKCU32, InstalledVersion, InstalledVersionText);
  if IsWin64 then
  begin
    CheckInstalledVersion(HKLM64, MachineVersion, MachineVersionText);
    CheckInstalledVersion(HKCU64, InstalledVersion, InstalledVersionText);
  end;

  LegacyMigration := IsPerUserInstall and (InstalledVersionText = '') and (MachineVersionText <> '');
  LegacyFromUpdater := LegacyMigration and IsCachedUpdate();
  if LegacyFromUpdater then Log('Starting current-user migration from the existing updater.');
  if LegacyMigration then
  begin
    FindLegacyUninstaller(HKLM32, ExpandConstant('{commonpf32}\Studio Downloader'));
    if IsWin64 and (LegacyUninstaller = '') then
    begin
      FindLegacyUninstaller(HKLM64, ExpandConstant('{commonpf64}\Studio Downloader'));
      if LegacyUninstaller = '' then
        FindLegacyUninstaller(HKLM64, ExpandConstant('{commonpf32}\Studio Downloader'));
    end;
  end;
  if LegacyMigration or (IsAdminInstallMode and (MachineVersion > InstalledVersion)) then
  begin
    InstalledVersion := MachineVersion;
    InstalledVersionText := MachineVersionText;
  end;

  if InstalledVersionText <> '' then
  begin
    if not StrToVersion('{#MyAppVersion}', SetupVersion) then
      RaiseException('Kurulum sürüm bilgisi okunamadı.');
    Comparison := ComparePackedVersion(InstalledVersion, SetupVersion);
    if Comparison = 0 then
    begin
      SuppressibleMsgBox('Vidyum zaten yüklü.' + #13#10 +
        'Yüklü sürüm: ' + InstalledVersionText + #13#10 +
        'Aynı sürümü tekrar kurmanıza gerek yok.', mbInformation, MB_OK, IDOK);
      Exit;
    end;
    if Comparison > 0 then
    begin
      SuppressibleMsgBox('Vidyum uygulamasının daha yeni bir sürümü zaten yüklü.' + #13#10 +
        'Yüklü sürüm: ' + InstalledVersionText + #13#10 +
        'Bu eski kurulum paketiyle devam edilemez.', mbInformation, MB_OK, IDOK);
      Exit;
    end;
  end;
  { No installation, or an older installed version: allow setup/update. }
  Result := True;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := LegacyFromUpdater and ((PageID = wpWelcome) or (PageID = wpSelectDir) or
    (PageID = wpSelectProgramGroup) or (PageID = wpSelectTasks));
end;

procedure CurPageChanged(PageID: Integer);
begin
  { Post BM_CLICK after the wizard has finished opening its ready or finish page. }
  if LegacyFromUpdater and ((PageID = wpReady) or (PageID = wpFinished)) then
    PostWizardMessage(WizardForm.NextButton.Handle, $00F5, 0, 0);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Destination: String;
begin
  Result := '';
  if LegacyMigration and (LegacyDir <> '') then
  begin
    Destination := AddBackslash(WizardDirValue);
    if Pos(Lowercase(AddBackslash(LegacyDir)), Lowercase(Destination)) = 1 then
      Result := 'Yeni Vidyum kurulumu için eski kurulumun dışında bir klasör seçin.';
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Code, WaitCount: Integer;
  Ready: Boolean;
  NotesDir: String;
begin
  if (CurStep <> ssPostInstall) or not LegacyMigration then Exit;
  Ready := Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\app-update.ps1') + '" Register',
    '', SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
  if Ready then
  begin
    NotesDir := ExpandConstant('{localappdata}\VideoDownloaderPro\updates');
    if ForceDirectories(NotesDir) then
      SaveStringToFile(AddBackslash(NotesDir) + 'installed-update.json',
        '{"version":"v{#MyAppVersion}","release_notes":"Vidyum art\u0131k kapal\u0131yken g\u00fcncellemeleri otomatik kurabilir. Uygulama a\u00e7\u0131kken yeni s\u00fcr\u00fcm\u00fc teklif eder. Ayarlar, ge\u00e7mi\u015f ve kuyruk korundu."}', False);
    if LegacyUninstaller <> '' then
    begin
      WaitCount := 0;
      while (WaitCount < 40) and CheckForMutexes('Local\VideoDownloaderPro.Desktop') do
      begin
        Sleep(250);
        WaitCount := WaitCount + 1;
      end;
      if not CheckForMutexes('Local\VideoDownloaderPro.Desktop') then
        if not ShellExec('runas', LegacyUninstaller, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART',
          ExtractFileDir(LegacyUninstaller), SW_SHOWNORMAL, ewWaitUntilTerminated, Code) or (Code <> 0) then
          Log('Legacy uninstall declined or incomplete. The current-user installation is ready.');
    end;
  end else
  begin
    Log('Background task registration failed. The previous installation was preserved.');
    SuppressibleMsgBox('Vidyum güncellendi, ancak Windows arka plan görevini kaydedemedi. Önceki kurulum korunuyor.', mbError, MB_OK, IDOK);
  end;
  if LegacyFromUpdater then
    Exec(ExpandConstant('{app}\YoutubePro.exe'), '', '', SW_SHOWNORMAL, ewNoWait, Code);
end;
