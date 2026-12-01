; Інсталятор програми «Перенесення даних» (Inno Setup 6)
; Збірка: build.bat або GitHub Actions. Версію можна передати: ISCC /DAppVersion=1.2.0 installer.iss

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#define AppName "Перенесення даних"
#define AppExe "pc-transfer.exe"

[Setup]
AppId={{FCC93FA2-B9F9-4094-BD9B-C0DE370C7B48}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=whyuxavier
AppPublisherURL=https://github.com/whyuxavier/pc-transfer
DefaultDirName={autopf}\PcTransfer
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=Output
OutputBaseFilename=PcTransfer-Setup
SetupIconFile=app.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "ukrainian"; MessagesFile: "compiler:Languages\Ukrainian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "dist\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
