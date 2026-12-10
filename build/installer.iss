#ifndef AppVersion
  #define AppVersion "2.0.0"
#endif

[Setup]
AppId={{8D5357F0-A101-4E21-9A01-100000000003}
AppName=Traductor de Audio en Tiempo Real (Suite IA)
AppVersion={#AppVersion}
AppPublisher=Suite IA Local (@deybar)
AppPublisherURL=https://deybar.github.io/Suite-IA-Local/
DefaultDirName={localappdata}\SuiteIALocal\apps\TraductorAudio
DefaultGroupName=Suite IA Local
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir={#OutputDir}
OutputBaseFilename=TraductorAudio-Setup-{#AppVersion}
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Crear acceso directo en el Escritorio"; GroupDescription: "Accesos directos:"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Traductor de Audio"; Filename: "{app}\TraductorAudio.exe"
Name: "{group}\Desinstalar Traductor de Audio"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Traductor de Audio"; Filename: "{app}\TraductorAudio.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\TraductorAudio.exe"; Description: "Ejecutar Traductor de Audio"; Flags: nowait postinstall skipifsilent
