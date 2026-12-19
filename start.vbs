Set objShell = CreateObject("WScript.Shell")
Set objFSO = CreateObject("Scripting.FileSystemObject")
strDir = objFSO.GetParentFolderName(WScript.ScriptFullName)
strPythonW = strDir & "\.venv\Scripts\pythonw.exe"
strScript = strDir & "\run.py"
objShell.Run """" & strPythonW & """ """ & strScript & """", 0, False
