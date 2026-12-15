; Installateur de Moby (Inno Setup) : installation pour l'utilisateur, sans droits administrateur.
; Le même AppId à chaque version : relancer l'installateur met à jour Moby au même endroit, jamais en double.
#ifndef MyVer
  #define MyVer "1.0.0"
#endif

[Setup]
AppId={{6F1B2C3D-8A4E-4F5B-9C7D-1E2F3A4B5C6D}
AppName=Moby
AppVersion={#MyVer}
AppVerName=Moby {#MyVer}
AppPublisher=Volyma
AppPublisherURL=https://github.com/Mathis-pin/Moby
AppSupportURL=https://github.com/Mathis-pin/Moby
AppUpdatesURL=https://github.com/Mathis-pin/Moby/releases/latest
DefaultDirName={localappdata}\Programs\Moby
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
OutputDir=..\setup
OutputBaseFilename=Moby-Setup
SetupIconFile=..\moby.ico
UninstallDisplayIcon={app}\Moby.exe
UninstallDisplayName=Moby
VersionInfoVersion={#MyVer}
VersionInfoCompany=Volyma
VersionInfoDescription=Moby — ta boîte à outils
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "Créer un raccourci sur le Bureau"; GroupDescription: "Raccourcis :"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist_dir\Moby\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\Moby"; Filename: "{app}\Moby.exe"; Comment: "Ta boîte à outils"
Name: "{userdesktop}\Moby"; Filename: "{app}\Moby.exe"; Comment: "Ta boîte à outils"; Tasks: desktopicon

[Run]
Filename: "{app}\Moby.exe"; Description: "Ouvrir Moby"; Flags: nowait postinstall skipifsilent
