' Instalador y controlador silencioso del protocolo contel-outlook://
' Sin ventana de PowerShell, instantaneo y abre el correo exacto en Outlook Classic (incluyendo buzones compartidos y direcciones Exchange).
Option Explicit

Dim args, fso, sh, appDir, scriptTarget, cmdLine
Set args = WScript.Arguments
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")

If args.Count = 0 Then
    appDir = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\Contelnet"
    If Not fso.FolderExists(appDir) Then
        fso.CreateFolder appDir
    End If
    scriptTarget = appDir & "\contel-outlook.vbs"
    fso.CopyFile WScript.ScriptFullName, scriptTarget, True

    sh.RegWrite "HKCU\Software\Classes\contel-outlook\", "URL:Contelnet Outlook Classic", "REG_SZ"
    sh.RegWrite "HKCU\Software\Classes\contel-outlook\URL Protocol", "", "REG_SZ"
    sh.RegWrite "HKCU\Software\Classes\contel-outlook\DefaultIcon\", "outlook.exe,1", "REG_SZ"
    cmdLine = "wscript.exe //nologo """ & scriptTarget & """ ""%1"""
    sh.RegWrite "HKCU\Software\Classes\contel-outlook\shell\open\command\", cmdLine, "REG_SZ"

    MsgBox "Protocolo contel-outlook:// instalado correctamente." & vbCrLf & vbCrLf & _
           "Ya puedes pulsar 'Abrir en Outlook' desde Odoo para abrir el correo exacto en Outlook Classic.", _
           vbInformation, "Contelnet - Outlook Classic"
    WScript.Quit 0
End If

Dim rawUrl, queryText, cleanQuery, fromEmail, bodyHint
rawUrl = args(0)
queryText = ExtractQueryParam(rawUrl, "q")
cleanQuery = StripReplyPrefixes(Trim(queryText))
fromEmail = LCase(Trim(ExtractQueryParam(rawUrl, "from")))
bodyHint = NormalizeSpaces(ExtractQueryParam(rawUrl, "b"))

OpenInOutlookClassic cleanQuery, fromEmail, bodyHint
WScript.Quit 0

Function ExtractQueryParam(url, paramName)
    Dim pos, rest, ampPos, encoded
    ExtractQueryParam = ""
    pos = InStr(1, url, "?" & paramName & "=", vbTextCompare)
    If pos = 0 Then
        pos = InStr(1, url, "&" & paramName & "=", vbTextCompare)
    End If
    If pos = 0 Then Exit Function
    rest = Mid(url, pos + Len(paramName) + 2)
    ampPos = InStr(1, rest, "&")
    If ampPos > 0 Then
        encoded = Left(rest, ampPos - 1)
    Else
        encoded = rest
    End If
    encoded = Replace(encoded, "+", " ")
    ExtractQueryParam = UrlDecodeUtf8(encoded)
End Function

Function UrlDecodeUtf8(str)
    Dim bytes(), count, i, ch, hexVal
    count = 0
    ReDim bytes(Len(str))
    i = 1
    Do While i <= Len(str)
        ch = Mid(str, i, 1)
        If ch = "%" And i + 2 <= Len(str) Then
            On Error Resume Next
            hexVal = CInt("&H" & Mid(str, i + 1, 2))
            If Err.Number = 0 Then
                bytes(count) = CByte(hexVal)
                count = count + 1
                i = i + 3
            Else
                Err.Clear
                bytes(count) = CByte(Asc(ch) And &HFF)
                count = count + 1
                i = i + 1
            End If
            On Error GoTo 0
        Else
            bytes(count) = CByte(Asc(ch) And &HFF)
            count = count + 1
            i = i + 1
        End If
    Loop
    If count = 0 Then
        UrlDecodeUtf8 = ""
        Exit Function
    End If
    ReDim Preserve bytes(count - 1)

    Dim xmlDoc, node, binData, stream
    Set xmlDoc = CreateObject("MSXML2.DOMDocument.6.0")
    Set node = xmlDoc.createElement("b")
    node.DataType = "bin.hex"
    Dim hexStr, j
    hexStr = ""
    For j = 0 To count - 1
        hexStr = hexStr & Right("0" & Hex(bytes(j)), 2)
    Next
    node.Text = hexStr
    binData = node.NodeTypedValue

    Set stream = CreateObject("ADODB.Stream")
    stream.Type = 1
    stream.Open
    stream.Write binData
    stream.Position = 0
    stream.Type = 2
    stream.Charset = "utf-8"
    UrlDecodeUtf8 = stream.ReadText
    stream.Close
End Function

Function NormalizeSpaces(s)
    Dim re
    Set re = New RegExp
    re.Global = True
    re.Pattern = "\s+"
    NormalizeSpaces = Trim(re.Replace(CStr(s & ""), " "))
End Function

Function StripReplyPrefixes(s)
    Dim re
    Set re = New RegExp
    re.IgnoreCase = True
    re.Global = False
    re.Pattern = "^((re|rv|fw|fwd|aw|sv)\s*:\s*)+"
    StripReplyPrefixes = Trim(re.Replace(s, ""))
End Function

Function GetSmtpAddress(item)
    Dim addr, exUser
    GetSmtpAddress = ""
    On Error Resume Next
    addr = LCase(Trim(item.SenderEmailAddress))
    If item.SenderEmailType = "EX" Then
        Set exUser = item.Sender.GetExchangeUser()
        If Not exUser Is Nothing Then
            If Len(exUser.PrimarySmtpAddress) > 0 Then
                addr = LCase(Trim(exUser.PrimarySmtpAddress))
            End If
        End If
    End If
    GetSmtpAddress = addr
    On Error GoTo 0
End Function

Sub BringItemToFront(item)
    Dim insp
    item.Display
    On Error Resume Next
    Set insp = item.GetInspector
    If Not insp Is Nothing Then
        If insp.WindowState = 1 Then insp.WindowState = 2
        insp.Activate
        WScript.Sleep 120
        If Not sh.AppActivate(insp.Caption) Then
            sh.AppActivate item.Subject
        End If
    Else
        WScript.Sleep 120
        sh.AppActivate item.Subject
    End If
    On Error GoTo 0
End Sub

Function FindMailInFolder(folder, subjectQuery, fromEmail, bodyHint, maxScan)
    Dim items, item, checked, subj, senderAddr, bodyNorm, shortHint
    Set FindMailInFolder = Nothing
    If folder Is Nothing Then Exit Function
    shortHint = Left(bodyHint, 45)
    On Error Resume Next
    Set items = folder.Items
    items.Sort "[ReceivedTime]", True
    checked = 0
    For Each item In items
        checked = checked + 1
        If checked > maxScan Then Exit For
        If item.Class = 43 Then
            ' 1. Coincidencia por asunto (si viene asunto real, p.ej. creado con +)
            If Len(subjectQuery) > 0 Then
                subj = item.Subject
                If InStr(1, subj, subjectQuery, vbTextCompare) > 0 Then
                    If Len(fromEmail) = 0 Or InStr(1, GetSmtpAddress(item), fromEmail, vbTextCompare) > 0 Then
                        Set FindMailInFolder = item
                        Exit Function
                    End If
                End If
            End If

            ' 2. Coincidencia por fragmento del cuerpo (para correos anadidos con el sobre)
            If Len(shortHint) >= 10 Then
                senderAddr = GetSmtpAddress(item)
                If Len(fromEmail) = 0 Or InStr(1, senderAddr, fromEmail, vbTextCompare) > 0 Then
                    bodyNorm = NormalizeSpaces(Left(item.Body, 1500))
                    If InStr(1, bodyNorm, shortHint, vbTextCompare) > 0 Then
                        Set FindMailInFolder = item
                        Exit Function
                    End If
                End If
            End If
        End If
    Next
    On Error GoTo 0
End Function

Sub OpenInOutlookClassic(subjectQuery, fromEmail, bodyHint)
    Dim ol, ns, store, inbox, sent, exp, foundItem
    On Error Resume Next
    Set ol = GetObject(, "Outlook.Application")
    If Err.Number <> 0 Or ol Is Nothing Then
        Err.Clear
        Set ol = CreateObject("Outlook.Application")
    End If
    On Error GoTo 0
    If ol Is Nothing Then Exit Sub

    Set ns = ol.GetNamespace("MAPI")
    Set foundItem = Nothing

    ' Buscar en Bandeja de entrada y Enviados de TODOS los buzones (principal + compartidos)
    On Error Resume Next
    For Each store In ns.Stores
        Set inbox = Nothing
        Set inbox = store.GetDefaultFolder(6)
        If Not inbox Is Nothing Then
            Set foundItem = FindMailInFolder(inbox, subjectQuery, fromEmail, bodyHint, 250)
            If Not foundItem Is Nothing Then Exit For
        End If

        Set sent = Nothing
        Set sent = store.GetDefaultFolder(5)
        If Not sent Is Nothing Then
            Set foundItem = FindMailInFolder(sent, subjectQuery, fromEmail, bodyHint, 100)
            If Not foundItem Is Nothing Then Exit For
        End If
    Next
    On Error GoTo 0

    If Not foundItem Is Nothing Then
        BringItemToFront foundItem
        Exit Sub
    End If

    ' Si no se encontro en ningun buzon, solo traer Outlook al frente (sin busqueda fea)
    Set exp = ol.ActiveExplorer
    If exp Is Nothing Then
        Set exp = ns.GetDefaultFolder(6).GetExplorer
        exp.Display
    End If
    On Error Resume Next
    If exp.WindowState = 1 Then exp.WindowState = 2
    exp.Activate
    WScript.Sleep 120
    If Not sh.AppActivate(exp.Caption) Then
        sh.AppActivate "Outlook"
    End If
    On Error GoTo 0
End Sub
