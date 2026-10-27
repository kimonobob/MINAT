; Instalador de MINAT para Windows (Inno Setup).
;
; Convierte dist/MINAT.exe en un instalador profesional: un setup.exe con
; asistente, ícono en el menú inicio y el escritorio, y desinstalador. El
; .exe ya es autocontenido -trae la interfaz adentro y genera sus datos y su
; llave maestra en el primer arranque-, así que el instalador solo tiene que
; ponerlo en su sitio y crear los accesos directos.
;
; Los datos del negocio NO viven junto al programa: MINAT los pone en
; %LOCALAPPDATA%\MINAT y los reutiliza aunque el programa cambie de carpeta.
; Por eso desinstalar o actualizar no borra la información; es a propósito.
;
; Cómo generarlo:
;   1. Instala Inno Setup (gratis): https://jrsoftware.org/isdl.php
;   2. Compila dist/MINAT.exe con:  python -m despliegue.construir_escritorio
;   3. Abre este archivo con Inno Setup y dale «Compile» (o corre ISCC.exe).
;   Sale «MINAT-Instalador.exe» en despliegue/salida/, listo para repartir.

#define MiNombre "MINAT"
#define MiVersion "0.4.6"
#define MiEmpresa "MINAT"
#define MiExe "MINAT.exe"

[Setup]
AppId={{8B9C1E2A-4D5F-4A6B-9C3D-MINAT0000001}
AppName={#MiNombre}
AppVersion={#MiVersion}
AppPublisher={#MiEmpresa}
; Se instala POR USUARIO, no en «Archivos de programa». No es un capricho:
; Windows no deja escribir en Archivos de programa sin permisos de
; administrador, y entonces MINAT no podría reemplazar su propio .exe al
; actualizarse -habría que reinstalar a mano cada vez-. Instalado en el
; perfil del usuario, la actualización automática funciona sin pedir nada.
; Es lo mismo que hacen Chrome y VS Code, y por la misma razón.
DefaultDirName={localappdata}\Programs\{#MiNombre}
DefaultGroupName={#MiNombre}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=salida
OutputBaseFilename=MINAT-Instalador
SetupIconFile=minat.ico
UninstallDisplayIcon={app}\{#MiExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "Crear un acceso directo en el escritorio"; GroupDescription: "Accesos directos:"

[Files]
; El .exe autocontenido. Se compila antes con construir_escritorio.
Source: "..\dist\MINAT.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\MINAT"; Filename: "{app}\{#MiExe}"
Name: "{group}\Desinstalar MINAT"; Filename: "{uninstallexe}"
Name: "{autodesktop}\MINAT"; Filename: "{app}\{#MiExe}"; Tasks: desktopicon

[Run]
; Ofrecer abrir MINAT al terminar la instalación.
Filename: "{app}\{#MiExe}"; Description: "Abrir MINAT ahora"; Flags: nowait postinstall skipifsilent
