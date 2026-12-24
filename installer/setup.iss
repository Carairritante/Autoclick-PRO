; Instalador do AutoClick Pro (Inno Setup 6). Gerado por build.py.
;
; Instala só para o usuário atual, sem pedir administrador. Os perfis ficam em
; %LOCALAPPDATA%\AutoClickPro\profiles, fora da pasta do programa: atualizar não
; mexe neles, e desinstalar só os apaga se a pessoa pedir.

#ifndef Version
  #error Use: python build.py
#endif
#define Name "AutoClick Pro"
#define Exe "AutoClickPro.exe"
; Pasta do instalar.bat, onde continuam os perfis
#define OldDir "{localappdata}\AutoClickPro"
#define Pinned "{userappdata}\Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar"
#define RunKey "Software\Microsoft\Windows\CurrentVersion\Run"
#define Site "https://github.com/Carairritante/Autoclick-PRO"

[Setup]
; Nunca mude o AppId: é por ele que o Windows reconhece a versão já instalada
AppId={{7B0C8E52-5D0E-4F0B-9C35-2A6F1E9D4C81}
AppName={#Name}
AppVersion={#Version}
AppVerName={#Name} {#Version}
AppPublisher=Nicolas (Carairritante)
AppPublisherURL={#Site}
AppSupportURL={#Site}/issues
AppUpdatesURL={#Site}/releases/latest
VersionInfoVersion={#Version}
PrivilegesRequired=lowest
DefaultDirName={autopf}\{#Name}
DisableProgramGroupPage=yes
DisableReadyPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=..\dist
OutputBaseFilename=AutoClickPro-Setup
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#Exe}
UninstallDisplayName={#Name}
WizardStyle=modern dynamic
WizardImageFile=lateral.png
WizardSmallImageFile=icone.png
Compression=lzma2/ultra64
SolidCompression=yes

[Languages]
Name: "ptbr"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "Criar atalho na Área de Trabalho"
Name: "startup"; Description: "Abrir junto com o Windows, escondido ao lado do relógio"; Flags: unchecked

[InstallDelete]
; Sobras da versão anterior deste instalador
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\tesseract"
; Programa antigo do instalar.bat. A pasta profiles\ fica.
Type: files; Name: "{userdesktop}\{#Name}.lnk"; Check: HadOldInstall
Type: files; Name: "{#OldDir}\desinstalar.bat"; Check: HadOldInstall
Type: files; Name: "{#OldDir}\AutoClickPro.py"; Check: HadOldInstall
Type: files; Name: "{#OldDir}\requirements.txt"; Check: HadOldInstall
Type: files; Name: "{#OldDir}\README.txt"; Check: HadOldInstall
Type: filesandordirs; Name: "{#OldDir}\core"; Check: HadOldInstall
Type: filesandordirs; Name: "{#OldDir}\studio"; Check: HadOldInstall
Type: filesandordirs; Name: "{#OldDir}\ui"; Check: HadOldInstall
Type: filesandordirs; Name: "{#OldDir}\assets"; Check: HadOldInstall
Type: filesandordirs; Name: "{#OldDir}\__pycache__"; Check: HadOldInstall

[Files]
Source: "..\dist\AutoClickPro\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\{#Name}"; Filename: "{app}\{#Exe}"; AppUserModelID: "AutoClickPro"
Name: "{userdesktop}\{#Name}"; Filename: "{app}\{#Exe}"; AppUserModelID: "AutoClickPro"; Tasks: desktopicon
; Quem tinha fixado a versão antiga na barra de tarefas continua com o ícone funcionando
Name: "{#Pinned}\{#Name}"; Filename: "{app}\{#Exe}"; AppUserModelID: "AutoClickPro"; Check: HadOldPin

[Registry]
Root: HKCU; Subkey: "{#RunKey}"; ValueType: string; ValueName: "AutoClickPro"; ValueData: """{app}\{#Exe}"" --bandeja"; Flags: uninsdeletevalue; Tasks: startup
Root: HKCU; Subkey: "{#RunKey}"; ValueType: none; ValueName: "AutoClickPro"; Flags: deletevalue; Tasks: not startup

[Run]
Filename: "{app}\{#Exe}"; Description: "Abrir o {#Name}"; Flags: nowait postinstall skipifsilent
; Atualização pedida dentro do app (core/updates.py)
Filename: "{app}\{#Exe}"; Parameters: "--atualizado"; Flags: nowait; Check: ReopenApp

[UninstallDelete]
Type: filesandordirs; Name: "{#OldDir}\atualizacao"

[Code]
const
  // O mesmo nome usado em AutoClickPro.py
  RunningMutex = 'Local\AutoClickPro_SingleInstance';

var
  OldInstall, OldPin: Boolean;

function HadOldInstall: Boolean;
begin
  Result := OldInstall;
end;

function ReopenApp: Boolean;
begin
  Result := ExpandConstant('{param:REABRIR|0}') = '1';
end;

function HadOldPin: Boolean;
begin
  Result := OldPin;
end;

function WaitForClose(Seconds: Integer): Boolean;
var
  I: Integer;
begin
  for I := 1 to Seconds * 5 do
  begin
    if not CheckForMutexes(RunningMutex) then
      Break;
    Sleep(200);
  end;
  Result := not CheckForMutexes(RunningMutex);
end;

// Pede para o app salvar e fechar; se ele travou, encerra.
function CloseApp: Boolean;
var
  Code: Integer;
begin
  Result := not CheckForMutexes(RunningMutex);
  if Result or not FileExists(ExpandConstant('{app}\{#Exe}')) then
    Exit;
  Exec(ExpandConstant('{app}\{#Exe}'), '--fechar', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := WaitForClose(10);
  if not Result then
  begin
    Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM {#Exe}', '', SW_HIDE, ewWaitUntilTerminated, Code);
    Result := WaitForClose(5);
  end;
  Sleep(500);  // o Windows ainda solta os arquivos por um instante
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  OldInstall := FileExists(ExpandConstant('{#OldDir}\AutoClickPro.py'));
  OldPin := OldInstall and FileExists(ExpandConstant('{#Pinned}\{#Name}.lnk'));
  // A versão antiga roda pelo Python e não sabe fechar a pedido do instalador
  while not CloseApp do
    if SuppressibleMsgBox('O AutoClick Pro está aberto.' + #13#10#13#10 +
        'Clique com o botão direito no ícone dele, ao lado do relógio, e escolha Sair. Depois clique em Repetir.',
        mbInformation, MB_RETRYCANCEL, IDCANCEL) = IDCANCEL then
    begin
      Result := 'O AutoClick Pro está aberto. Feche o app e instale de novo.';
      Exit;
    end;
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if Step = usUninstall then
    CloseApp
  else if (Step = usPostUninstall) and DirExists(ExpandConstant('{#OldDir}\profiles')) then
    if SuppressibleMsgBox('Apagar também os seus macros, atalhos e ajustes?' + #13#10#13#10 +
        'Escolha Não se pretende instalar o AutoClick Pro de novo.',
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
      DelTree(ExpandConstant('{#OldDir}'), True, True, True);
end;
