' Abre la app sin ninguna ventana de comandos: doble clic aqui.
' Requiere haber corrido una vez: pip install -e .
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
shell.CurrentDirectory = fso.GetParentFolderName(WScript.ScriptFullName)
shell.Run "pythonw -m cfdi_app", 1, False
