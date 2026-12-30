Option Explicit

Private Sub Workbook_Open()
    NewGame
    HookKeys
End Sub

Private Sub Workbook_Activate()
    HookKeys
    If Me.ActiveSheet.Name = shGame.Name Then ResumeClock
End Sub

Private Sub Workbook_Deactivate()
    UnhookKeys
    PauseClock
End Sub

' Edits outside the game (report, settings) should be offered for saving on close.
Private Sub Workbook_SheetChange(ByVal Sh As Object, ByVal Target As Range)
    If Sh.Name <> shGame.Name Then SetUserDirty True
End Sub

Private Sub Workbook_AfterSave(ByVal Success As Boolean)
    If Success Then SetUserDirty False
End Sub
