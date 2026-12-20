; Installateur de Moby (Inno Setup) : demande où installer (Program Files par défaut), pour tous ou seulement pour soi.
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
DefaultDirName={autopf}\Moby
DisableDirPage=no
UsePreviousAppDir=yes
DisableProgramGroupPage=yes
DisableWelcomePage=no
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
UsePreviousPrivileges=yes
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
; force : ferme aussi les programmes restés ouverts par une ancienne version (serveurs de la dictée…),
; sinon l'installation silencieuse d'une mise à jour s'annulait et Moby ne se rouvrait pas
CloseApplications=force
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
Name: "{autoprograms}\Moby"; Filename: "{app}\Moby.exe"; Comment: "Ta boîte à outils"
Name: "{autodesktop}\Moby"; Filename: "{app}\Moby.exe"; Comment: "Ta boîte à outils"; Tasks: desktopicon

[Run]
Filename: "{app}\Moby.exe"; Description: "Ouvrir Moby"; Flags: nowait postinstall skipifsilent
; mise à jour automatique (installation silencieuse) : Moby se rouvre tout seul
Filename: "{app}\Moby.exe"; Flags: nowait runasoriginaluser; Check: WizardSilent
