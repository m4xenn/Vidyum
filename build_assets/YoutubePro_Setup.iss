; Version and project root are supplied by scripts/build_release.py.
#ifndef MyAppVersion
  #error Run scripts/build_release.py to supply the version from version.json
#endif
#ifndef ProjectRoot
  #error ProjectRoot is required
#endif

[Setup]
; Preserve the identity of the original Studio Downloader installer.
AppId=Studio Downloader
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
PrivilegesRequired=admin
WizardStyle=modern
MinVersion=10.0
ArchitecturesAllowed=x64compatible

[Files]
Source: "{#ProjectRoot}\dist\YoutubePro\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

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
Filename: "{app}\YoutubePro.exe"; Description: "Vidyum'u başlat"; Flags: nowait postinstall skipifsilent runasoriginaluser

[Code]
procedure CheckInstalledVersion(RootKey: Integer; const AppKey: String;
  var HighestVersion: Int64; var HighestVersionText: String);
var
  VersionText: String;
  ParsedVersion: Int64;
begin
  if RegQueryStringValue(RootKey,
    'Software\Microsoft\Windows\CurrentVersion\Uninstall\' + AppKey + '_is1',
    'DisplayVersion', VersionText) then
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

function InitializeSetup(): Boolean;
var
  InstalledVersion, SetupVersion: Int64;
  InstalledVersionText: String;
  Comparison: Integer;
begin
  Result := False;
  InstalledVersion := 0;
  InstalledVersionText := '';
  { Check the original installer identity in both Windows registry views. }
  CheckInstalledVersion(HKLM32, 'Studio Downloader', InstalledVersion, InstalledVersionText);
  CheckInstalledVersion(HKCU32, 'Studio Downloader', InstalledVersion, InstalledVersionText);
  if IsWin64 then
  begin
    CheckInstalledVersion(HKLM64, 'Studio Downloader', InstalledVersion, InstalledVersionText);
    CheckInstalledVersion(HKCU64, 'Studio Downloader', InstalledVersion, InstalledVersionText);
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
