; Kura installer hooks for the Tauri NSIS template.
;
; For a per-user install, Tauri's default folder is $LOCALAPPDATA\Kura, which
; is also where kura-server keeps the library (KURA_DATA_DIR default). Keep the
; program files apart from the data: when the installer would use that default,
; install to $LOCALAPPDATA\Programs\Kura instead. A folder the user picked, or
; the folder of a previous install, is left untouched.
!macro NSIS_HOOK_PREINSTALL
  ${If} $INSTDIR == "$LOCALAPPDATA\${PRODUCTNAME}"
    StrCpy $INSTDIR "$LOCALAPPDATA\Programs\${PRODUCTNAME}"
    SetOutPath $INSTDIR
  ${EndIf}
!macroend
