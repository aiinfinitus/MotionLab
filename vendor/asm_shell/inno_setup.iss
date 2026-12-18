; Phase 11 — versão vem de /DAppVersion (tools/build_release.py lê
; VERSION). Fallback mantém o script compilável isoladamente.
#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

[Setup]
; INFORMAÇÕES BÁSICAS DO APLICATIVO
AppName=AnimatedSlidesMaker
; AppId próprio do AnimatedSlidesMaker — NÃO reutilizar o do WhiteboardMaker
AppId=com.bazilio.animatedslidesmaker
AppVersion={#AppVersion}
AppPublisher=Bazilio
AppPublisherURL=https://github.com/araujobazilio/AnimatedSlidesMaker
AppSupportURL=https://github.com/araujobazilio/AnimatedSlidesMaker
AppUpdatesURL=https://github.com/araujobazilio/AnimatedSlidesMaker

; CONFIGURAÇÕES DE INSTALAÇÃO E DIRETÓRIOS
DefaultDirName={autopf}\AnimatedSlidesMaker
DefaultGroupName=AnimatedSlidesMaker
DisableProgramGroupPage=yes

; DIRETÓRIOS DE SAÍDA DO INSTALADOR (Onde o setup.exe será salvo)
OutputDir=.\InnoSetup_Output
OutputBaseFilename=AnimatedSlidesMaker-Setup_v{#AppVersion}

; ÍCONES E APARÊNCIA
SetupIconFile=.\assets\app.ico
UninstallDisplayIcon={app}\AnimatedSlidesMaker.exe
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

; FECHAR APLICATIVO EM USO
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Criar um atalho na Área de Trabalho"; GroupDescription: "Atalhos adicionais:"

[Files]
; INCLUI TODOS OS ARQUIVOS GERADOS PELO PYINSTALLER
Source: ".\dist\AnimatedSlidesMaker\AnimatedSlidesMaker.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: ".\dist\AnimatedSlidesMaker\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
; ATALHO NO MENU INICIAR
Name: "{group}\AnimatedSlidesMaker"; Filename: "{app}\AnimatedSlidesMaker.exe"
Name: "{group}\Desinstalar AnimatedSlidesMaker"; Filename: "{uninstallexe}"

; ATALHO NA ÁREA DE TRABALHO
Name: "{autodesktop}\AnimatedSlidesMaker"; Filename: "{app}\AnimatedSlidesMaker.exe"; Tasks: desktopicon; IconFilename: "{app}\_internal\assets\app.ico"

[Run]
; OPÇÃO PARA RODAR APÓS INSTALARMOS
Filename: "{app}\AnimatedSlidesMaker.exe"; Description: "Lançar o AnimatedSlidesMaker"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Sentinelas/marcadores criados em runtime dentro de {app} (não são
; dados do usuário — dados ficam em %APPDATA%, preservado).
Type: files; Name: "{app}\_internal\asm-scene-engine\browser\chromium_headless_shell-*\DEPENDENCIES_VALIDATED"
