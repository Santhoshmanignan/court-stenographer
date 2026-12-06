Set oWS = WScript.CreateObject("WScript.Shell")
sDesktop = oWS.SpecialFolders("Desktop")
sProjectDir = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
Set oLink = oWS.CreateShortcut(sDesktop & "\Court Stenographer.lnk")
oLink.TargetPath = sProjectDir & "\Start Court Stenographer.bat"
oLink.WorkingDirectory = sProjectDir
oLink.Description = "Open Court Stenographer Assistant"
oLink.WindowStyle = 7
oLink.Save
MsgBox "Done! A shortcut named 'Court Stenographer' has been placed on your Desktop.", 64, "Court Stenographer Setup"
