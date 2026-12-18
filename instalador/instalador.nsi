; Instalador do Raimundinho Discord Sound (NSIS 3, Unicode)
Unicode true
SetCompressor /SOLID lzma
RequestExecutionLevel user

!define APP      "Raimundinho Discord Sound"
!define APPKEY   "RaimundinhoDiscordSound"
!define VERSAO   "1.0.0"
!ifdef NSIS_WIN32_MAKENSIS
  !define S "\"            ; separador de pastas do Windows
!else
  !define S "/"
!endif
!define FONTE    "${__FILEDIR__}${S}.."
!define UNINST   "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPKEY}"

Name "${APP}"
OutFile "${__FILEDIR__}${S}Instalar Raimundinho Discord Sound.exe"
InstallDir "$LOCALAPPDATA\Programs\${APP}"
InstallDirRegKey HKCU "Software\${APPKEY}" "Pasta"
BrandingText "${APP} ${VERSAO}"

VIProductVersion "${VERSAO}.0"
VIAddVersionKey /LANG=1046 "ProductName" "${APP}"
VIAddVersionKey /LANG=1046 "FileDescription" "Instalador do ${APP}"
VIAddVersionKey /LANG=1046 "FileVersion" "${VERSAO}"
VIAddVersionKey /LANG=1046 "ProductVersion" "${VERSAO}"
VIAddVersionKey /LANG=1046 "LegalCopyright" "Uso pessoal"

!include "MUI2.nsh"
!include "LogicLib.nsh"

!define MUI_ICON   "${FONTE}${S}icone.ico"
!define MUI_UNICON "${FONTE}${S}icone.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "Bem-vindo ao ${APP}"
!define MUI_WELCOMEPAGE_TEXT "Este assistente instala o ${APP}: o bot de áudio e música para o Discord, com o painel de controle.$\r$\n$\r$\nNa instalação, o Python e os componentes do bot são baixados automaticamente (precisa de internet e leva alguns minutos na primeira vez). Uma janela preta vai mostrar o progresso — é normal.$\r$\n$\r$\nNão precisa ser administrador."
!define MUI_FINISHPAGE_TITLE "${APP} instalado"
!define MUI_FINISHPAGE_TEXT "Pronto! O ${APP} está no Menu Iniciar e na Área de Trabalho.$\r$\n$\r$\nDica: com o painel aberto, clique com o botão direito no ícone dele na barra de tarefas e escolha “Fixar na barra de tarefas”."
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Abrir o ${APP} agora"
!define MUI_FINISHPAGE_RUN_FUNCTION AbrirPainel

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "PortugueseBR"

; Fecha o painel (e o bot) se estiverem abertos, para poder trocar os arquivos.
!macro FecharApp
  DetailPrint "Fechando o ${APP}, se estiver aberto..."
  ${If} ${FileExists} "$INSTDIR\.venv\Scripts\python.exe"
    nsExec::Exec '"$INSTDIR\.venv\Scripts\python.exe" "$INSTDIR\painel.pyw" --sair'
    Pop $0
    Sleep 2500
  ${EndIf}
  nsExec::Exec `powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process | Where-Object { $$_.Name -match '^(python|pythonw|ffmpeg|deno)' -and $$_.CommandLine -like '*$INSTDIR*' } | ForEach-Object { Stop-Process -Id $$_.ProcessId -Force -ErrorAction SilentlyContinue }"`
  Pop $0
!macroend

Function AbrirPainel
  ${If} ${FileExists} "$INSTDIR\.venv\Scripts\pythonw.exe"
    Exec '"$INSTDIR\.venv\Scripts\pythonw.exe" "$INSTDIR\painel.pyw"'
  ${Else}
    Exec '"$INSTDIR\ABRIR_PAINEL.bat"'
  ${EndIf}
FunctionEnd

!macro CriarAtalho ARQUIVO
  ${If} ${FileExists} "$INSTDIR\.venv\Scripts\pythonw.exe"
    CreateShortCut "${ARQUIVO}" "$INSTDIR\.venv\Scripts\pythonw.exe" '"$INSTDIR\painel.pyw"' "$INSTDIR\icone.ico" 0 SW_SHOWNORMAL "" "Bot de áudio e música para Discord"
  ${Else}
    CreateShortCut "${ARQUIVO}" "$INSTDIR\ABRIR_PAINEL.bat" "" "$INSTDIR\icone.ico" 0 SW_SHOWMINIMIZED "" "Bot de áudio e música para Discord"
  ${EndIf}
!macroend

Section "Instalar"
  SetShellVarContext current
  !insertmacro FecharApp

  SetOutPath "$INSTDIR"
  File "${FONTE}${S}bot.py"
  File "${FONTE}${S}comum.py"
  File "${FONTE}${S}painel.pyw"
  File "${FONTE}${S}requirements.txt"
  File "${FONTE}${S}ABRIR_PAINEL.bat"
  File "${FONTE}${S}LEIAME.md"
  File "${FONTE}${S}icone.ico"
  Delete "$INSTDIR\.venv\requirements.ok"   ; força conferir os componentes desta versão

  DetailPrint "Preparando o Python e os componentes do bot (pode levar alguns minutos)..."
  ExecWait '"$SYSDIR\cmd.exe" /c ""$INSTDIR\ABRIR_PAINEL.bat" --instalar"' $0
  ${If} $0 != 0
    MessageBox MB_ICONEXCLAMATION|MB_OK "A preparação dos componentes não terminou (código $0). Confira sua internet; ao abrir o ${APP}, ele tenta de novo sozinho."
  ${EndIf}

  WriteUninstaller "$INSTDIR\Desinstalar.exe"
  !insertmacro CriarAtalho "$SMPROGRAMS\${APP}.lnk"
  !insertmacro CriarAtalho "$DESKTOP\${APP}.lnk"

  WriteRegStr HKCU "Software\${APPKEY}" "Pasta" "$INSTDIR"
  WriteRegStr HKCU "${UNINST}" "DisplayName" "${APP}"
  WriteRegStr HKCU "${UNINST}" "DisplayIcon" "$INSTDIR\icone.ico"
  WriteRegStr HKCU "${UNINST}" "DisplayVersion" "${VERSAO}"
  WriteRegStr HKCU "${UNINST}" "Publisher" "Raimundinho"
  WriteRegStr HKCU "${UNINST}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST}" "UninstallString" '"$INSTDIR\Desinstalar.exe"'
  WriteRegStr HKCU "${UNINST}" "QuietUninstallString" '"$INSTDIR\Desinstalar.exe" /S'
  WriteRegDWORD HKCU "${UNINST}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST}" "NoRepair" 1
  WriteRegDWORD HKCU "${UNINST}" "EstimatedSize" 450000
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  !insertmacro FecharApp

  Delete "$SMPROGRAMS\${APP}.lnk"
  Delete "$DESKTOP\${APP}.lnk"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "RaimundinhoDiscordSound"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "BotDeAudioDiscord"
  DeleteRegKey HKCU "${UNINST}"
  DeleteRegKey HKCU "Software\${APPKEY}"

  RMDir /r "$INSTDIR\.venv"
  RMDir /r "$INSTDIR\__pycache__"
  Delete "$INSTDIR\bot.py"
  Delete "$INSTDIR\comum.py"
  Delete "$INSTDIR\painel.pyw"
  Delete "$INSTDIR\requirements.txt"
  Delete "$INSTDIR\ABRIR_PAINEL.bat"
  Delete "$INSTDIR\LEIAME.md"
  Delete "$INSTDIR\icone.ico"

  MessageBox MB_YESNO|MB_ICONQUESTION "Apagar também suas configurações?$\r$\n$\r$\n(token do bot, dispositivos, comandos e o login do YouTube)$\r$\n$\r$\nEscolha Não se pretende instalar de novo depois." /SD IDYES IDNO manter
    RMDir /r "$INSTDIR\perfil_youtube"
    Delete "$INSTDIR\config.json"
    Delete "$INSTDIR\.env"
    Delete "$INSTDIR\cookies.txt"
    Delete "$INSTDIR\cookies_youtube.txt"
  manter:
  Delete "$INSTDIR\Desinstalar.exe"
  RMDir "$INSTDIR"
SectionEnd
