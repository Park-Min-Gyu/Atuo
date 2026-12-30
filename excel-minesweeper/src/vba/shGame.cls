Option Explicit

Private Sub Worksheet_BeforeDoubleClick(ByVal Target As Range, Cancel As Boolean)
    If Not Intersect(Target, Me.Range("Level")) Is Nothing Then Exit Sub
    Cancel = True
    PlayCell Target, False
End Sub

Private Sub Worksheet_BeforeRightClick(ByVal Target As Range, Cancel As Boolean)
    If Intersect(Target, Me.Range("Board")) Is Nothing Then Exit Sub
    Cancel = True
    PlayCell Target, True
End Sub

Private Sub Worksheet_Change(ByVal Target As Range)
    If Intersect(Target, Me.Range("Level")) Is Nothing Then Exit Sub
    NewGame
End Sub

Private Sub Worksheet_Activate()
    HookKeys
    ResumeClock
End Sub

Private Sub Worksheet_Deactivate()
    HookKeys
    PauseClock
End Sub
