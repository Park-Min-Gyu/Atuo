Option Explicit

' Minesweeper disguised as a monthly inspection sheet.
' This source is ASCII only on purpose: every Korean string lives in cells of the
' hidden settings sheet (shData), so the game works on any Windows/Mac language setting.
' Cells are addressed through workbook names (Board, Level, KpiTime ...) made by build.py.

Private Const MAX_ROWS As Long = 16
Private Const MAX_COLS As Long = 30

Private Const ST_HIDDEN As Long = 0
Private Const ST_OPEN As Long = 1
Private Const ST_FLAG As Long = 2

Private Const PH_READY As Long = 0
Private Const PH_PLAY As Long = 1
Private Const PH_WIN As Long = 2
Private Const PH_LOSE As Long = 3

' Columns of the LevelTable name on shData
Private Const LV_NAME As Long = 1
Private Const LV_ROWS As Long = 2
Private Const LV_COLS As Long = 3
Private Const LV_MINES As Long = 4
Private Const LV_BEST As Long = 5
Private Const LV_WINS As Long = 6
Private Const LV_LOSSES As Long = 7

Private mMine(1 To 16, 1 To 30) As Boolean
Private mNum(1 To 16, 1 To 30) As Long
Private mState(1 To 16, 1 To 30) As Long
Private mStarted As Boolean
Private mLevel As Long
Private mRows As Long
Private mCols As Long
Private mMines As Long
Private mPhase As Long
Private mOpened As Long
Private mFlags As Long
Private mBoomRow As Long
Private mBoomCol As Long
Private mClockOn As Boolean
Private mClockFrom As Date
Private mElapsed As Double
Private mUserDirty As Boolean

' ---------------------------------------------------------------- entry points

Public Sub NewGame()
    On Error GoTo Failed
    BeginUpdate
    ResetGame
    Render
    ShowMessage "MsgReady"
    EndUpdate
    Exit Sub
Failed:
    ReportError
End Sub

Public Sub PlayCell(ByVal Target As Range, ByVal WantFlag As Boolean)
    Dim r As Long, c As Long
    If Not mStarted Then NewGame
    If Not FindCell(Target, r, c) Then Exit Sub
    If mPhase = PH_WIN Or mPhase = PH_LOSE Then Exit Sub

    On Error GoTo Failed
    BeginUpdate
    If WantFlag Then
        ToggleFlag r, c
    ElseIf mState(r, c) = ST_OPEN Then
        OpenAround r, c
    ElseIf mState(r, c) = ST_HIDDEN Then
        OpenCell r, c
    End If
    CheckWin
    Render
    EndUpdate
    Exit Sub
Failed:
    ReportError
End Sub

Public Sub KeyOpen()
    PlayCell ActiveCell, False
End Sub

Public Sub KeyFlag()
    PlayCell ActiveCell, True
End Sub

' Esc: jump to the decoy report, Esc again: back to the game.
Public Sub BossKey()
    If ThisWorkbook.ActiveSheet.Name = shReport.Name Then
        shGame.Activate
    Else
        shReport.Activate
    End If
End Sub

Public Sub HookKeys()
    Dim onBoard As Boolean
    onBoard = (ThisWorkbook.ActiveSheet.Name = shGame.Name)
    SetKey "{ESC}", "BossKey", True
    SetKey "1", "KeyOpen", onBoard
    SetKey "2", "KeyFlag", onBoard
    SetKey "{97}", "KeyOpen", onBoard
    SetKey "{98}", "KeyFlag", onBoard
End Sub

Public Sub UnhookKeys()
    SetKey "{ESC}", "", False
    SetKey "1", "", False
    SetKey "2", "", False
    SetKey "{97}", "", False
    SetKey "{98}", "", False
End Sub

Public Sub PauseClock()
    If mClockOn Then
        mElapsed = mElapsed + (Now - mClockFrom)
        mClockOn = False
    End If
End Sub

Public Sub ResumeClock()
    If mPhase = PH_PLAY And Not mClockOn Then
        mClockFrom = Now
        mClockOn = True
    End If
End Sub

Public Sub SetUserDirty(ByVal Dirty As Boolean)
    mUserDirty = Dirty
End Sub

' ---------------------------------------------------------------- rules

Private Sub ResetGame()
    Dim r As Long, c As Long
    Randomize
    mLevel = CurrentLevel()
    With shData.Range("LevelTable")
        mRows = .Cells(mLevel, LV_ROWS).Value
        mCols = .Cells(mLevel, LV_COLS).Value
        mMines = .Cells(mLevel, LV_MINES).Value
    End With
    For r = 1 To MAX_ROWS
        For c = 1 To MAX_COLS
            mMine(r, c) = False
            mNum(r, c) = 0
            mState(r, c) = ST_HIDDEN
        Next c
    Next r
    mPhase = PH_READY
    mOpened = 0
    mFlags = 0
    mBoomRow = 0
    mBoomCol = 0
    mClockOn = False
    mElapsed = 0
    mStarted = True
End Sub

Private Function CurrentLevel() As Long
    Dim i As Long, chosen As String
    chosen = CStr(shGame.Range("Level").Cells(1, 1).Value)
    CurrentLevel = 1
    For i = 1 To 3
        If CStr(shData.Range("LevelTable").Cells(i, LV_NAME).Value) = chosen Then CurrentLevel = i
    Next i
End Function

' Mines are placed after the first click, never on or next to the clicked cell.
Private Sub PlaceMines(ByVal safeRow As Long, ByVal safeCol As Long)
    Dim pool(1 To 480) As Long
    Dim n As Long, i As Long, k As Long, tmp As Long
    Dim r As Long, c As Long, dr As Long, dc As Long
    For r = 1 To mRows
        For c = 1 To mCols
            If Abs(r - safeRow) > 1 Or Abs(c - safeCol) > 1 Then
                n = n + 1
                pool(n) = (r - 1) * mCols + (c - 1)
            End If
        Next c
    Next r
    For i = 1 To mMines
        k = i + Int(Rnd * (n - i + 1))
        tmp = pool(k)
        pool(k) = pool(i)
        pool(i) = tmp
        mMine(tmp \ mCols + 1, tmp Mod mCols + 1) = True
    Next i
    For r = 1 To mRows
        For c = 1 To mCols
            For dr = -1 To 1
                For dc = -1 To 1
                    If InBoard(r + dr, c + dc) Then
                        If mMine(r + dr, c + dc) Then mNum(r, c) = mNum(r, c) + 1
                    End If
                Next dc
            Next dr
        Next c
    Next r
End Sub

Private Function InBoard(ByVal r As Long, ByVal c As Long) As Boolean
    InBoard = (r >= 1 And r <= mRows And c >= 1 And c <= mCols)
End Function

Private Sub ToggleFlag(ByVal r As Long, ByVal c As Long)
    If mState(r, c) = ST_HIDDEN Then
        mState(r, c) = ST_FLAG
        mFlags = mFlags + 1
    ElseIf mState(r, c) = ST_FLAG Then
        mState(r, c) = ST_HIDDEN
        mFlags = mFlags - 1
    End If
End Sub

Private Sub OpenCell(ByVal r As Long, ByVal c As Long)
    Dim stackRow(1 To 480) As Long, stackCol(1 To 480) As Long
    Dim top As Long, dr As Long, dc As Long, nr As Long, nc As Long

    If mPhase = PH_READY Then
        PlaceMines r, c
        mPhase = PH_PLAY
        ResumeClock
        ShowMessage "MsgPlay"
    End If
    If mPhase <> PH_PLAY Or mState(r, c) <> ST_HIDDEN Then Exit Sub
    If mMine(r, c) Then
        Explode r, c
        Exit Sub
    End If

    mState(r, c) = ST_OPEN
    mOpened = mOpened + 1
    top = 1
    stackRow(1) = r
    stackCol(1) = c
    Do While top > 0
        r = stackRow(top)
        c = stackCol(top)
        top = top - 1
        If mNum(r, c) = 0 Then
            For dr = -1 To 1
                For dc = -1 To 1
                    nr = r + dr
                    nc = c + dc
                    If InBoard(nr, nc) Then
                        If mState(nr, nc) = ST_HIDDEN Then
                            mState(nr, nc) = ST_OPEN
                            mOpened = mOpened + 1
                            top = top + 1
                            stackRow(top) = nr
                            stackCol(top) = nc
                        End If
                    End If
                Next dc
            Next dr
        End If
    Loop
End Sub

' Double-click on an open number: open its neighbours when enough flags are set.
Private Sub OpenAround(ByVal r As Long, ByVal c As Long)
    Dim dr As Long, dc As Long, flags As Long
    If mNum(r, c) = 0 Then Exit Sub
    For dr = -1 To 1
        For dc = -1 To 1
            If InBoard(r + dr, c + dc) Then
                If mState(r + dr, c + dc) = ST_FLAG Then flags = flags + 1
            End If
        Next dc
    Next dr
    If flags <> mNum(r, c) Then Exit Sub
    For dr = -1 To 1
        For dc = -1 To 1
            If InBoard(r + dr, c + dc) Then
                If mState(r + dr, c + dc) = ST_HIDDEN Then OpenCell r + dr, c + dc
            End If
        Next dc
    Next dr
End Sub

Private Sub Explode(ByVal r As Long, ByVal c As Long)
    PauseClock
    mPhase = PH_LOSE
    mBoomRow = r
    mBoomCol = c
    With shData.Range("LevelTable").Cells(mLevel, LV_LOSSES)
        .Value = Val(.Value) + 1
    End With
    mUserDirty = True
    ShowMessage "MsgLose"
End Sub

Private Sub CheckWin()
    Dim r As Long, c As Long, seconds As Long, best As Range
    If mPhase <> PH_PLAY Then Exit Sub
    If mOpened < mRows * mCols - mMines Then Exit Sub
    PauseClock
    mPhase = PH_WIN
    For r = 1 To mRows
        For c = 1 To mCols
            If mMine(r, c) Then mState(r, c) = ST_FLAG
        Next c
    Next r
    mFlags = mMines
    With shData.Range("LevelTable").Cells(mLevel, LV_WINS)
        .Value = Val(.Value) + 1
    End With
    mUserDirty = True
    seconds = ElapsedSeconds()
    If seconds < 1 Then seconds = 1
    Set best = shData.Range("LevelTable").Cells(mLevel, LV_BEST)
    If Val(best.Value) = 0 Or seconds < Val(best.Value) Then
        best.Value = seconds
        ShowMessage "MsgRecord"
    Else
        ShowMessage "MsgWin"
    End If
End Sub

Private Function ElapsedSeconds() As Long
    Dim total As Double
    total = mElapsed
    If mClockOn Then total = total + (Now - mClockFrom)
    ElapsedSeconds = CLng(total * 86400)
End Function

' ---------------------------------------------------------------- drawing

Private Sub Render()
    Dim v() As Variant, r As Long, c As Long
    Dim symFlag As String, symMine As String, symWrong As String
    ReDim v(1 To MAX_ROWS, 1 To MAX_COLS)
    symFlag = shGame.Range("SymFlag").Value
    symMine = shGame.Range("SymMine").Value
    symWrong = shGame.Range("SymWrong").Value

    For r = 1 To MAX_ROWS
        For c = 1 To MAX_COLS
            v(r, c) = ""  ' an explicit "" clears the cell; Empty is not reliable everywhere
        Next c
    Next r
    For r = 1 To mRows
        For c = 1 To mCols
            If mState(r, c) = ST_OPEN Then
                v(r, c) = mNum(r, c)
            ElseIf mState(r, c) = ST_FLAG Then
                v(r, c) = symFlag
                If mPhase = PH_LOSE And Not mMine(r, c) Then v(r, c) = symWrong
            ElseIf mPhase = PH_LOSE And mMine(r, c) Then
                v(r, c) = symMine
            End If
        Next c
    Next r
    shGame.Range("Board").Value = v

    shGame.Range("ActRows").Value = mRows
    shGame.Range("ActCols").Value = mCols
    shGame.Range("Phase").Value = mPhase
    shGame.Range("BoomRow").Value = mBoomRow
    shGame.Range("BoomCol").Value = mBoomCol

    shGame.Range("KpiRemain").Cells(1, 1).Value = mMines - mFlags
    shGame.Range("KpiRate").Cells(1, 1).Value = mOpened / (mRows * mCols - mMines)
    shGame.Range("KpiTime").Cells(1, 1).Value = ElapsedSeconds() / 86400
    With shData.Range("LevelTable")
        If Val(.Cells(mLevel, LV_BEST).Value) > 0 Then
            shGame.Range("KpiBest").Cells(1, 1).Value = .Cells(mLevel, LV_BEST).Value / 86400
        Else
            shGame.Range("KpiBest").Cells(1, 1).Value = "-"
        End If
        shGame.Range("KpiWin").Cells(1, 1).Value = Val(.Cells(mLevel, LV_WINS).Value)
        shGame.Range("KpiLose").Cells(1, 1).Value = Val(.Cells(mLevel, LV_LOSSES).Value)
    End With
End Sub

' Picks one random non-empty line from a message list on shData.
Private Sub ShowMessage(ByVal listName As String)
    Dim n As Long, i As Long, picked As Long
    With shData.Range(listName)
        For i = 1 To .Rows.Count
            If Len(CStr(.Cells(i, 1).Value)) > 0 Then n = i
        Next i
        If n = 0 Then Exit Sub
        picked = 1 + Int(Rnd * n)
        shGame.Range("StatusText").Cells(1, 1).Value = CStr(.Cells(picked, 1).Value)
    End With
End Sub

' ---------------------------------------------------------------- plumbing

Private Function FindCell(ByVal Target As Range, ByRef r As Long, ByRef c As Long) As Boolean
    FindCell = False
    If Target Is Nothing Then Exit Function
    If Target.Parent.Name <> shGame.Name Then Exit Function
    If Target.Rows.Count > 1 Or Target.Columns.Count > 1 Then Exit Function
    r = Target.Row - shGame.Range("Board").Row + 1
    c = Target.Column - shGame.Range("Board").Column + 1
    FindCell = InBoard(r, c)
End Function

Private Sub SetKey(ByVal keyName As String, ByVal macroName As String, ByVal Enable As Boolean)
    On Error Resume Next
    If Enable Then
        Application.OnKey keyName, "'" & Replace(ThisWorkbook.Name, "'", "''") & "'!" & macroName
    Else
        Application.OnKey keyName
    End If
    On Error GoTo 0
End Sub

Private Sub BeginUpdate()
    Application.ScreenUpdating = False
    Application.EnableEvents = False
    shGame.Unprotect
End Sub

Private Sub EndUpdate()
    shGame.Protect
    Application.EnableEvents = True
    Application.ScreenUpdating = True
    ' Playing alone must not trigger the "save changes?" prompt.
    If Not mUserDirty Then ThisWorkbook.Saved = True
End Sub

Private Sub ReportError()
    Dim text As String
    text = "Error " & Err.Number & ": " & Err.Description
    On Error Resume Next
    EndUpdate
    MsgBox text, vbExclamation
End Sub
