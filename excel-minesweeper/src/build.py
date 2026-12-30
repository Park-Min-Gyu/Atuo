"""엑셀 지뢰찾기 두 파일을 만든다.  사용법: python build.py

 - 월간_리스크_점검표.xlsm            매크로(VBA) 버전. 더블클릭/우클릭으로 플레이
 - 월간_리스크_점검표_매크로없음.xlsx  수식 전용 버전. 칸에 1/2 를 입력해 플레이
"""
import json
import re
import shutil
import tempfile
import zipfile
from datetime import date
from pathlib import Path

import xlsxwriter
from xlsxwriter.utility import xl_col_to_name, xl_rowcol_to_cell

import vba_project as vba

HERE = Path(__file__).parent
OUT = HERE.parent
FONT = "맑은 고딕"
GAME, REPORT, HELP, DATA, POOL = "점검표", "보고서", "안내", "설정", "판"

LEVELS = [("인턴 (9×9)", 9, 9, 10), ("대리 (16×16)", 16, 16, 40), ("부장 (16×30)", 16, 30, 99)]
ITEMS = ["전력 설비", "소방 시설", "출입 보안", "서버 백업", "네트워크", "재고 실사", "차량 운행",
         "계약 만료", "개인정보", "미수금", "협력사", "안전 교육", "법규 대응", "비상 연락망",
         "보험 갱신", "환경 관리"]

# 화면 배치 (0 부터 세는 행/열)
ROWS, COLS = 16, 30
TOP, LEFT = 8, 3            # 판의 왼쪽 위 = D9
HELPER = 35                 # AJ 열: 숨긴 상태값
CODE = 37                   # AL 열부터: 수식 버전의 칸 상태 코드 (숨김)
CELL_PX = 26

FLAG, MINE, WRONG = "▲", "●", "×"
GREEN, GREEN_DARK, INK, MUTED, LINE = "#217346", "#185C37", "#262626", "#7F7F7F", "#BFC9C2"
NUMBER_COLORS = ["#1F5FBF", "#2E7D32", "#C62828", "#283593", "#8D3B1B", "#00797A", "#262626", "#6B6B6B"]

MESSAGES = {
    "MsgReady": ["아무 칸이나 더블클릭하세요. 첫 칸은 항상 안전합니다.",
                 "오늘도 무사히. 첫 칸을 더블클릭하면 점검이 시작됩니다."],
    "MsgPlay": ["점검 중입니다. 숫자는 주변 8칸에 숨은 리스크 개수입니다."],
    "MsgWin": ["전 항목 이상 없음. 퇴근하셔도 좋습니다.",
               "완벽한 점검입니다. 커피 한 잔 하고 오세요.",
               "리스크 0건. 이 실력이면 승진입니다.",
               "점검 완료. 이제 진짜 일을 하셔도 됩니다."],
    "MsgRecord": ["최고 기록입니다! 인사 고과에는 반영되지 않습니다.",
                  "최고 기록 경신. 자랑은 퇴근 후에 하세요."],
    "MsgLose": ["리스크 발생. 상사는 아직 모릅니다.",
                "사고가 접수됐습니다. 새로 시작하면 없던 일이 됩니다.",
                "괜찮습니다. 진짜 보고서는 멀쩡합니다.",
                "리스크 발생. 사유서는 안 쓰셔도 됩니다."],
}

# 보고서 시트의 가상 실적: 지점, 분기 목표, 1~3번째 달, 전년 동기 (백만 원)
BRANCHES = [
    ("강남", 1850, 612, 598, 671, 1742), ("종로", 1420, 455, 471, 468, 1398),
    ("여의도", 1560, 498, 512, 577, 1465), ("판교", 1380, 487, 463, 502, 1287),
    ("수원", 980, 312, 298, 335, 961), ("인천", 1050, 341, 329, 352, 1034),
    ("대전", 870, 276, 291, 284, 829), ("대구", 940, 298, 287, 311, 958),
    ("부산", 1260, 402, 418, 437, 1192), ("광주", 760, 241, 236, 258, 742),
    ("울산", 690, 218, 209, 224, 701), ("제주", 520, 187, 176, 162, 489),
]


class Book:
    """두 버전이 함께 쓰는 서식과 시트."""

    def __init__(self, path, macro):
        self.macro = macro
        self.wb = xlsxwriter.Workbook(str(path))
        self.formats, self.names = {}, {}
        self.wb.set_calc_mode("auto")
        self.wb.set_size(22000, 14000)

    def f(self, **props):
        base = {"font_name": FONT, "font_size": 10, "font_color": INK, "valign": "vcenter"}
        base.update(props)
        key = json.dumps(base, sort_keys=True)
        if key not in self.formats:
            self.formats[key] = self.wb.add_format(base)
        return self.formats[key]

    def cf(self, **props):  # 조건부 서식용 (글꼴 이름/크기는 넣을 수 없음)
        key = "cf" + json.dumps(props, sort_keys=True)
        if key not in self.formats:
            self.formats[key] = self.wb.add_format(props)
        return self.formats[key]

    def name(self, label, sheet, r, c, r2=None, c2=None):
        ref = xl_rowcol_to_cell(r, c, True, True)
        if r2 is not None:
            ref += ":" + xl_rowcol_to_cell(r2, c2, True, True)
        self.wb.define_name(label, f"='{sheet}'!{ref}")
        self.names[label] = sheet

    # ------------------------------------------------------------ 점검표 (게임 화면)
    def game_frame(self, ws, kpis, guide):
        f = self.f
        ws.hide_gridlines(2)
        ws.set_column_pixels(0, 0, 14, f())
        ws.set_column_pixels(1, 1, 36, f())
        ws.set_column_pixels(2, 2, 104, f())
        ws.set_column_pixels(LEFT, LEFT + COLS - 1, CELL_PX, f())
        ws.set_column_pixels(HELPER, HELPER, 60, f(), {"hidden": True})
        for r, h in enumerate([8, 34, 20, 20, 30, 28, 8, 24]):
            ws.set_row_pixels(r, h)
        for r in range(TOP, TOP + ROWS):
            ws.set_row_pixels(r, CELL_PX)
        ws.merge_range(1, 1, 1, 8, "월간 리스크 점검표", f(font_size=16, bold=True, font_color=GREEN_DARK))
        ws.write(2, 1, guide, f(font_size=9, font_color=MUTED))

        for label, c1, c2, value, props in kpis:
            head = f(font_size=9, bg_color="#E8F0EB", font_color=GREEN_DARK, align="center", border=1, border_color=LINE)
            body = f(font_size=11, bold=True, align="center", border=1, border_color=LINE, **props)
            ws.merge_range(3, c1, 3, c2, label, head)
            ws.merge_range(4, c1, 4, c2, "", body)
            if isinstance(value, tuple):
                ws.write_formula(4, c1, value[0], body, value[1])
            else:
                ws.write(4, c1, value, body)
        ws.data_validation(4, 1, 4, 1, {
            "validate": "list", "source": f"='{DATA}'!$A$4:$A$6",
            "error_title": "점검 등급", "error_message": "목록에서 골라 주세요."})

        # 행/열 머리글: 난이도에 맞는 만큼만 보인다
        ws.write(7, 1, "No.", f(bold=True, font_color="white", bg_color=GREEN, align="center", border=1, border_color=GREEN_DARK))
        ws.write(7, 2, "점검 항목", f(bold=True, font_color="white", bg_color=GREEN, align="center", border=1, border_color=GREEN_DARK))
        first = LEVELS[0]
        for c in range(COLS):
            ws.write_formula(7, LEFT + c, f"=IF({c + 1}<=ActCols,{c + 1},\"\")", f(font_size=9, align="center"),
                             c + 1 if c < first[2] else "")
        for r, item in enumerate(ITEMS):
            show = r < first[1]
            ws.write_formula(TOP + r, 1, f"=IF({r + 1}<=ActRows,{r + 1},\"\")", f(align="center", font_color=MUTED), r + 1 if show else "")
            ws.write_formula(TOP + r, 2, f"=IF({r + 1}<=ActRows,\"{item}\",\"\")", f(indent=1), item if show else "")
        h = xl_col_to_name(HELPER)
        ws.conditional_format(7, LEFT, 7, LEFT + COLS - 1, {
            "type": "formula", "criteria": f"=COLUMN()-{LEFT}<=${h}$2",
            "format": self.cf(bg_color=GREEN, font_color="#FFFFFF", bold=True, border=1, border_color=GREEN_DARK)})
        ws.conditional_format(TOP, 1, TOP + ROWS - 1, 2, {
            "type": "formula", "criteria": f"=ROW()-{TOP}<=${h}$1",
            "format": self.cf(border=1, border_color=LINE, bg_color="#F7FAF8")})
        for phase, props in ((2, dict(bg_color="#C6E7D0", font_color=GREEN_DARK)),
                             (3, dict(bg_color="#F8D7D3", font_color="#9C1C12"))):
            ws.conditional_format(5, 1, 5, 24, {
                "type": "formula", "criteria": f"=${h}$3={phase}", "format": self.cf(bold=True, **props)})
        for i, label in enumerate(["ActRows", "ActCols", "Phase", "BoomRow", "BoomCol"]):
            self.name(label, GAME, i, HELPER)
        self.name("Board", GAME, TOP, LEFT, TOP + ROWS - 1, LEFT + COLS - 1)
        self.name("Level", GAME, 4, 1)
        self.name("StatusText", GAME, 5, 1)
        ws.set_landscape()
        ws.fit_to_pages(1, 1)
        ws.set_selection(TOP, LEFT, TOP, LEFT)

    def board_rules(self, ws, test):
        """칸 상태별 색. test(상태) 는 조건식을 돌려준다. 수식 버전은 표시 문자까지 서식으로 바꾼다."""
        grid = dict(border=1, border_color="#D5DDD8")
        looks = [("boom", dict(bg_color="#C62828", font_color="#FFFFFF", bold=True), MINE),
                 ("mine", dict(bg_color="#F8D7D3", font_color="#7F1D1D"), MINE),
                 ("wrong", dict(bg_color="#EDEDED", font_color="#9C1C12", bold=True), WRONG),
                 ("flag", dict(bg_color="#FFF0C2", font_color="#C05A00"), FLAG)]
        looks += [(n, dict(bg_color="#FFFFFF", font_color=NUMBER_COLORS[n - 1], bold=True), str(n)) for n in range(1, 9)]
        looks += [(0, dict(bg_color="#FFFFFF"), None),
                  ("hidden", dict(bg_color="#C9D6CE", border=1, border_color="#A9BBB0"), None)]
        for state, props, symbol in looks:
            props = {**grid, **props}
            if not self.macro:
                props["num_format"] = f'"{symbol}";"{symbol}";"{symbol}"' if symbol else ";;;"
            ws.conditional_format(TOP, LEFT, TOP + ROWS - 1, LEFT + COLS - 1, {
                "type": "formula", "criteria": test(state), "format": self.cf(**props), "stop_if_true": True})

    # ------------------------------------------------------------ 보고서 (위장용)
    def report(self, ws):
        f = self.f
        ws.hide_gridlines(2)
        ws.set_column_pixels(0, 0, 14)
        ws.set_column_pixels(1, 1, 90)
        ws.set_column_pixels(2, 9, 84)
        ws.set_row_pixels(1, 34)
        q_end = "EDATE(TODAY(),-3)"  # 직전 분기에 속한 날짜
        today = date.today()
        year, quarter = (today.year, (today.month - 1) // 3) if today.month > 3 else (today.year - 1, 4)
        ws.write_formula(1, 1, f'=YEAR({q_end})&"년 "&ROUNDUP(MONTH({q_end})/3,0)&"분기 지점별 영업실적"',
                         f(font_size=16, bold=True, font_color=GREEN_DARK), f"{year}년 {quarter}분기 지점별 영업실적")
        ws.write(2, 1, "(단위: 백만 원)", f(font_size=9, font_color=MUTED))

        head = f(bold=True, font_color="white", bg_color=GREEN, align="center", border=1, border_color=GREEN_DARK)
        line = dict(border=1, border_color=LINE)
        num, pct = f(num_format="#,##0", **line), f(num_format="0.0%", align="right", **line)
        total = dict(bold=True, bg_color="#E8F0EB", **line)
        row = 4
        ws.set_row_pixels(row, 24)
        ws.write(row, 1, "지점", head)
        ws.write(row, 2, "목표", head)
        for i in range(3):
            ws.write_formula(row, 3 + i, f'=(ROUNDUP(MONTH({q_end})/3,0)-1)*3+{i + 1}&"월"', head, f"{quarter * 3 - 2 + i}월")
        for c, text in enumerate(["합계", "달성률", "전년 동기", "증감률"], 6):
            ws.write(row, c, text, head)
        first, last = row + 2, row + 1 + len(BRANCHES)  # 엑셀 행 번호
        for i, (name, goal, a, b, c3, prev) in enumerate(BRANCHES):
            r, x = row + 1 + i, row + 2 + i
            ws.write(r, 1, name, f(align="center", **line))
            for c, v in ((2, goal), (3, a), (4, b), (5, c3), (8, prev)):
                ws.write(r, c, v, num)
            s = a + b + c3
            ws.write_formula(r, 6, f"=SUM(D{x}:F{x})", num, s)
            ws.write_formula(r, 7, f"=G{x}/C{x}", pct, s / goal)
            ws.write_formula(r, 9, f"=G{x}/I{x}-1", pct, s / prev - 1)
        t, tx = row + 1 + len(BRANCHES), row + 2 + len(BRANCHES)
        ws.write(t, 1, "합계", f(align="center", **total))
        cols = list(zip(*[(g, a, b, c, a + b + c, 0, p) for _, g, a, b, c, p in BRANCHES]))
        sums = {c: sum(cols[c - 2]) for c in (2, 3, 4, 5, 6, 8)}
        for c, v in sums.items():
            col = xl_col_to_name(c)
            ws.write_formula(t, c, f"=SUM({col}{first}:{col}{last})", f(num_format="#,##0", **total), v)
        ws.write_formula(t, 7, f"=G{tx}/C{tx}", f(num_format="0.0%", **total), sums[6] / sums[2])
        ws.write_formula(t, 9, f"=G{tx}/I{tx}-1", f(num_format="0.0%", **total), sums[6] / sums[8] - 1)
        ws.conditional_format(row + 1, 7, t - 1, 7, {"type": "cell", "criteria": "<", "value": 0.95,
                                                     "format": self.cf(font_color="#C62828")})
        ws.conditional_format(row + 1, 9, t, 9, {"type": "cell", "criteria": "<", "value": 0,
                                                 "format": self.cf(font_color="#C62828")})
        chart = self.wb.add_chart({"type": "column"})
        for c, label, color in ((2, "목표", "#C3CFC8"), (6, "실적", GREEN)):
            chart.add_series({"name": label, "categories": [REPORT, row + 1, 1, t - 1, 1],
                              "values": [REPORT, row + 1, c, t - 1, c], "fill": {"color": color}, "gap": 60})
        chart.set_title({"name": "지점별 목표 대비 실적", "name_font": {"name": FONT, "size": 11, "color": INK}})
        chart.set_legend({"position": "top", "font": {"name": FONT, "size": 9}})
        chart.set_x_axis({"num_font": {"name": FONT, "size": 9}, "line": {"color": LINE}})
        chart.set_y_axis({"num_font": {"name": FONT, "size": 9}, "num_format": "#,##0",
                          "major_gridlines": {"visible": True, "line": {"color": "#E6ECE8"}}, "line": {"none": True}})
        chart.set_size({"width": 762, "height": 250})
        chart.set_chartarea({"border": {"color": LINE}})
        ws.insert_chart(t + 2, 1, chart)
        ws.set_landscape()
        ws.fit_to_pages(1, 1)

    # ------------------------------------------------------------ 안내
    def help(self, ws, sections):
        f = self.f
        ws.hide_gridlines(2)
        ws.set_column_pixels(0, 0, 14)
        ws.set_column_pixels(1, 1, 170)
        ws.set_column_pixels(2, 2, 640)
        ws.set_row_pixels(1, 34)
        ws.write(1, 1, "엑셀 지뢰찾기 안내", f(font_size=16, bold=True, font_color=GREEN_DARK))
        r = 3
        for title, rows in sections:
            ws.write(r, 1, title, f(bold=True, font_size=11, font_color=GREEN_DARK, bottom=1, bottom_color=GREEN))
            ws.write_blank(r, 2, None, f(bottom=1, bottom_color=GREEN))
            r += 1
            for left, right in rows:
                width = sum(13 if ord(ch) > 0x2000 else 7 for ch in right)  # 대략적인 글자 폭(px)
                ws.set_row_pixels(r, 22 * (1 + width // 620))
                ws.write(r, 1, left, f(bold=True, valign="top"))
                ws.write(r, 2, right, f(text_wrap=True, valign="top"))
                r += 1
            r += 1

    # ------------------------------------------------------------ 설정 (숨김)
    def settings(self, ws, with_records):
        f, bold = self.f(), self.f(bold=True)
        ws.set_column(0, 0, 16)
        ws.write(0, 0, "게임 설정", bold)
        heads = ["등급", "행", "열", "리스크 수"] + (["최고 기록(초)", "완료", "사고"] if with_records else [])
        ws.write_row(2, 0, heads, bold)
        for i, level in enumerate(LEVELS):
            ws.write_row(3 + i, 0, list(level) + ([0, 0, 0] if with_records else []), f)
        self.name("LevelTable", DATA, 3, 0, 5, len(heads) - 1)
        ws.write(8, 0, "화면 문구 (바꿔 써도 됩니다. 목록마다 최대 8줄)", bold)
        for c, (key, lines) in enumerate(MESSAGES.items()):
            col = 1 + c
            ws.set_column(col, col, 14)
            ws.write(9, col, key, bold)
            ws.write_column(10, col, lines, f)
            self.name(key, DATA, 10, col, 17, col)


RULES = ("규칙", [
    ("목표", "숨은 리스크(지뢰)를 피해서 나머지 칸을 모두 확인하면 완료입니다."),
    ("숫자", "그 칸을 둘러싼 8칸 안에 있는 지뢰 개수입니다. 빈 흰 칸은 주변에 지뢰가 없다는 뜻입니다."),
    ("점검 등급", "인턴 9×9 (지뢰 10개), 대리 16×16 (40개), 부장 16×30 (99개). 목록에서 고릅니다."),
])


# ==================================================================== 매크로 버전
def build_macro(path):
    book = Book(path, macro=True)
    wb = book.wb
    ws, report, guide, data = (wb.add_worksheet(n) for n in (GAME, REPORT, HELP, DATA))
    code_names = {"shGame": ws, "shReport": report, "shHelp": guide, "shData": data}
    wb.set_vba_name("ThisWorkbook")
    for name, sheet in code_names.items():
        sheet.set_vba_name(name)

    level = LEVELS[0]
    timefmt = {"num_format": '[m]"분 "ss"초"'}
    book.game_frame(ws, [
        ("점검 등급", 1, 2, level[0], {"locked": False, "bg_color": "#FFFBE6"}),
        ("잔여 리스크", 3, 6, level[3], {"num_format": "0"}),
        ("점검률", 7, 10, 0, {"num_format": "0%"}),
        ("소요 시간", 11, 14, 0, timefmt),
        ("최고 기록", 15, 18, "-", timefmt),
        ("완료", 19, 21, 0, {"num_format": "0"}),
        ("사고", 22, 24, 0, {"num_format": "0"}),
    ], f"더블클릭: 확인   ·   우클릭: 보류({FLAG})   ·   숫자 더블클릭: 주변 한 번에 확인   ·   Esc: 보고서로 전환")
    for label, col in (("KpiRemain", 3), ("KpiRate", 7), ("KpiTime", 11), ("KpiBest", 15), ("KpiWin", 19), ("KpiLose", 22)):
        book.name(label, GAME, 4, col)
    ws.merge_range(5, 1, 5, 24, "매크로가 꺼져 있습니다. 위쪽 알림 줄에서 [콘텐츠 사용]을 눌러 주세요. 안 되면 '안내' 시트를 보세요.",
                   book.f(indent=1, bg_color="#F2F2F2"))
    for i, value in enumerate([level[1], level[2], 0, 0, 0, FLAG, MINE, WRONG]):
        ws.write(i, HELPER, value)
    cell = book.f(align="center", font_size=11, num_format="0;;;@")
    for r in range(ROWS):
        for c in range(COLS):
            ws.write_blank(TOP + r, LEFT + c, None, cell)

    a, h = xl_rowcol_to_cell(TOP, LEFT), xl_col_to_name(HELPER)

    def test(state):
        return {
            "boom": f"=AND(ROW()-{TOP}=${h}$4,COLUMN()-{LEFT}=${h}$5)",
            "flag": f"={a}=${h}$6", "mine": f"={a}=${h}$7", "wrong": f"={a}=${h}$8",
            "hidden": f"=AND({a}=\"\",ROW()-{TOP}<=${h}$1,COLUMN()-{LEFT}<=${h}$2)",
        }.get(state, f"=AND(ISNUMBER({a}),{a}={state})")
    book.board_rules(ws, test)
    for i, label in enumerate(["SymFlag", "SymMine", "SymWrong"]):
        book.name(label, GAME, 5 + i, HELPER)

    x = 0
    for text, fill, ink in (("새 점검", GREEN, "#FFFFFF"), ("보고서", "#FFFFFF", GREEN_DARK)):
        ws.insert_textbox(1, 11, text, {
            "x_offset": x, "y_offset": 4, "width": 88, "height": 26, "object_position": 3,
            "font": {"name": FONT, "size": 10, "bold": True, "color": ink},
            "align": {"vertical": "middle", "horizontal": "center"},
            "fill": {"color": fill}, "line": {"color": GREEN, "width": 1}})
        x += 98
    ws.protect()

    book.report(report)
    book.help(guide, [
        ("하는 법", [
            ("더블클릭", "칸을 확인합니다. 첫 칸은 항상 안전합니다."),
            ("우클릭", f"지뢰라고 생각하는 칸에 보류 표시({FLAG})를 합니다. 한 번 더 하면 지워집니다."),
            ("숫자 칸 더블클릭", "주변 보류 표시 수가 숫자와 같으면 나머지 칸을 한 번에 확인합니다. 표시가 틀렸으면 지뢰가 터집니다."),
            ("키보드", "방향키로 옮기고 1 = 확인, 2 = 보류."),
            ("Esc", "보고서 시트로 바로 전환합니다. 다시 누르면 돌아옵니다. 보고서를 보는 동안 시간은 멈춥니다."),
        ]),
        RULES,
        ("매크로가 안 켜질 때", [
            ("노란 알림 줄", "[콘텐츠 사용]을 누르면 바로 시작됩니다."),
            ("빨간 알림 줄", "인터넷에서 받은 파일이라 차단된 상태입니다. 파일을 닫고 → 탐색기에서 파일 우클릭 → 속성 → 아래쪽 [차단 해제] 체크 → 확인 → 다시 엽니다."),
            ("그래도 안 되면", "회사에서 매크로를 막아 둔 것입니다. '매크로없음' 파일을 쓰세요."),
        ]),
        ("알아두기", [
            ("보고서 시트", "숫자는 전부 지어낸 예시입니다. 실제 업무 표로 바꿔 두면 더 자연스럽습니다."),
            ("기록 저장", "최고 기록과 완료/사고 횟수는 파일을 저장해야 남습니다."),
        ]),
    ])
    book.settings(data, with_records=True)
    data.hide()

    modules = [vba.Module("ThisWorkbook", (HERE / "vba/ThisWorkbook.cls").read_text(), vba.DOC_WORKBOOK)]
    modules += [vba.Module(n, (HERE / f"vba/{n}.cls").read_text(), vba.DOC_SHEET) for n in code_names]
    modules += [vba.Module("modGame", (HERE / "vba/modGame.bas").read_text())]
    # 엑셀은 다른 시트를 가리키는 이름을 쓰면 실행 중 오류(1004)를 내므로 빌드할 때 걸러낸다.
    sheet_of = {"shGame": GAME, "shData": DATA, "Me": GAME}
    for m in modules:
        for owner, label in re.findall(r'\b(shGame|shData|Me)\.Range\("(\w+)"\)', m.code):
            assert book.names.get(label) == sheet_of[owner], f"{m.name}: {owner}.Range({label})"
    with tempfile.TemporaryDirectory() as tmp:
        blob = Path(tmp) / "vbaProject.bin"
        blob.write_bytes(vba.build(modules))
        wb.add_vba_project(str(blob))
        wb.close()
    attach_macros(path, ["NewGame", "BossKey"])


def attach_macros(path, macros):
    """XlsxWriter 의 텍스트 상자에는 매크로 지정 기능이 없어서 도형 XML 에 직접 넣는다."""
    queue, tmp = list(macros), path.with_suffix(".tmp")
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            body = src.read(info)
            if re.fullmatch(r"xl/drawings/drawing\d+\.xml", info.filename):
                body = re.sub(r'<xdr:sp macro=""', lambda m: f'<xdr:sp macro="[0]!{queue.pop(0)}"', body.decode()).encode()
            dst.writestr(info, body)
    assert not queue, "버튼에 매크로가 연결되지 않았습니다"
    shutil.move(tmp, path)


# ==================================================================== 매크로 없는 버전
def build_formula(path):
    pools = json.loads((HERE / "boards.json").read_text())
    count = len(pools[0])
    book = Book(path, macro=False)
    wb, f = book.wb, book.f
    ws, report, guide, data, pool = (wb.add_worksheet(n) for n in (GAME, REPORT, HELP, DATA, POOL))
    level = LEVELS[0]
    nums, zones, start = pools[0][0]
    rows, cols, mines = level[1:]

    # 처음 상태(입력 없음)의 계산값. 제한된 보기에서도 판이 보이도록 수식과 함께 저장한다.
    def num0(r, c):
        return int(nums[r * cols + c]) if r < rows and c < cols else -1

    def zone0(r, c):
        return ord(zones[r * cols + c]) - 64 if num0(r, c) == 0 else 0

    seed0 = [[int(0 <= r < ROWS and 0 <= c < COLS and zone0(r, c) == start) for c in range(-1, COLS + 1)] for r in range(-1, ROWS + 1)]

    def open0(r, c):
        return int(num0(r, c) >= 0 and any(seed0[r + 1 + i][c + 1 + j] for i in (-1, 0, 1) for j in (-1, 0, 1)))

    opened0 = sum(open0(r, c) for r in range(ROWS) for c in range(COLS))
    safe = rows * cols - mines

    book.game_frame(ws, [
        ("점검 등급", 1, 2, level[0], {"locked": False, "bg_color": "#FFFBE6"}),
        (f"점검 번호 (1~{count})", 3, 6, 1, {"locked": False, "bg_color": "#FFFBE6", "num_format": "0"}),
        ("잔여 리스크", 7, 10, ("=MineCount-FlagCount", mines), {"num_format": "0"}),
        ("점검률", 11, 14, ("=OpenCount/SafeCount", opened0 / safe), {"num_format": "0%"}),
        ("남은 칸", 15, 18, ("=SafeCount-OpenCount", safe - opened0), {"num_format": "0"}),
    ], f"칸에 숫자 입력   →   1: 확인   ·   2: 보류({FLAG})   ·   0: 취소   ·   Ctrl+Z: 없던 일로")
    book.name("GameNo", GAME, 4, 3)
    ws.data_validation(4, 3, 4, 3, {"validate": "integer", "criteria": "between", "minimum": 1, "maximum": count,
                                    "error_title": "점검 번호", "error_message": f"1부터 {count} 사이의 숫자를 넣어 주세요."})
    board_ref = f"{xl_rowcol_to_cell(TOP, LEFT, True, True)}:{xl_rowcol_to_cell(TOP + ROWS - 1, LEFT + COLS - 1, True, True)}"
    link = dict(font_size=10, bold=True, align="center", border=1, border_color=GREEN)
    for c1, c2, target, text, props in ((11, 14, board_ref, "판 비우기", dict(bg_color="#E8F0EB", font_color=GREEN_DARK)),
                                        (16, 19, "$B$2", "보고서", dict(bg_color="#FFFFFF", font_color=GREEN_DARK))):
        sheet = GAME if c1 == 11 else REPORT
        fmt = f(**link, **props)
        ws.merge_range(1, c1, 1, c2, "", fmt)
        ws.write_url(1, c1, f"internal:'{sheet}'!{target}", fmt, text)
    ws.write(2, 16, "새 판:  [판 비우기] 클릭 → 0 → Ctrl+Enter → 점검 번호 바꾸기", f(font_size=9, font_color=GREEN_DARK))

    pick = lambda key: f"INDEX({key},MOD(GameNo-1,{len(MESSAGES[key])})+1)"
    status = (f'=IF(Phase=3,{pick("MsgLose")}&"  (Ctrl+Z 로 되돌릴 수 있습니다)",IF(Phase=2,{pick("MsgWin")},'
              f'IF(BlankCount>0,"빈칸이 있으면 숫자가 안 보입니다. [판 비우기] 클릭 → 0 → Ctrl+Enter 로 채워 주세요.",'
              f'"점검 중입니다. 숫자는 주변 8칸에 숨은 리스크 개수입니다. 모든 판은 찍지 않고 풀 수 있습니다.")))')
    status_fmt = f(indent=1, bg_color="#F2F2F2")
    ws.merge_range(5, 1, 5, 24, "", status_fmt)
    ws.write_formula(5, 1, status, status_fmt, "점검 중입니다. 숫자는 주변 8칸에 숨은 리스크 개수입니다. 모든 판은 찍지 않고 풀 수 있습니다.")

    # 입력 칸: 0(그대로) / 1(확인) / 2(보류). 화면 문자는 전부 조건부 서식이 그린다.
    cell = f(align="center", font_size=11, num_format=";;;", locked=False)
    for r in range(ROWS):
        for c in range(COLS):
            ws.write_number(TOP + r, LEFT + c, 0, cell)
    ws.data_validation(TOP, LEFT, TOP + ROWS - 1, LEFT + COLS - 1, {
        "validate": "integer", "criteria": "between", "minimum": 0, "maximum": 2,
        "error_title": "입력", "error_message": "1 = 확인, 2 = 보류, 0 = 취소 중에서 입력해 주세요."})

    # 설정 시트: 계산 영역
    book.settings(data, with_records=False)
    calc = [("LevelNo", "=MATCH(Level,INDEX(LevelTable,0,1),0)", 1),
            ("PoolRow", f"=(LevelNo-1)*{count}+MOD(GameNo-1,{count})+1", 1),
            ("MineCount", "=INDEX(LevelTable,LevelNo,4)", mines),
            ("StartZone", f"=INDEX('{POOL}'!$C$1:$C${3 * count},PoolRow)", start),
            ("NumText", f"=INDEX('{POOL}'!$A$1:$A${3 * count},PoolRow)", nums),
            ("ZoneText", f"=INDEX('{POOL}'!$B$1:$B${3 * count},PoolRow)", zones),
            ("SafeCount", "=ActRows*ActCols-MineCount", safe),
            ("OpenCount", "=SUMPRODUCT(OpenMap*(NumMap<9))", opened0),
            ("LostCount", "=SUMPRODUCT((NumMap=9)*(Board=1))", 0),
            ("FlagCount", "=SUMPRODUCT((NumMap>=0)*(OpenMap=0)*(Board=2))", 0),
            ("BlankCount", '=SUMPRODUCT((NumMap>=0)*(Board=""))', 0)]
    data.set_column(7, 7, 14)
    for i, (label, formula, value) in enumerate(calc):
        data.write(2 + i, 7, label, f())
        data.write_formula(2 + i, 8, formula, f(), value)
        book.name(label, DATA, 2 + i, 8)
    ws.write_formula(0, HELPER, "=INDEX(LevelTable,LevelNo,2)", None, rows)
    ws.write_formula(1, HELPER, "=INDEX(LevelTable,LevelNo,3)", None, cols)
    ws.write_formula(2, HELPER, "=IF(LostCount>0,3,IF(OpenCount=SafeCount,2,1))", None, 1)

    # 네 겹의 지도: 숫자 → 빈칸 구역 → 열린 구역 → 열린 칸
    layer = {name: 21 + i * 20 for i, name in enumerate(["NumMap", "ZoneMap", "SeedMap", "OpenMap"])}
    for name, base in layer.items():
        data.write(base - 2, 0, name, f(bold=True))
        book.name(name, DATA, base, 1, base + ROWS - 1, COLS)
    at = lambda name, r, c: xl_rowcol_to_cell(layer[name] + r, 1 + c)
    for r in range(ROWS):
        for c in range(COLS):
            pos = f"{r}*ActCols+{c + 1}"
            put = lambda name, formula, value: data.write_formula(layer[name] + r, 1 + c, formula, None, value)
            put("NumMap", f"=IF(AND({r + 1}<=ActRows,{c + 1}<=ActCols),VALUE(MID(NumText,{pos},1)),-1)", num0(r, c))
            put("ZoneMap", f"=IF({at('NumMap', r, c)}=0,CODE(MID(ZoneText,{pos},1))-64,0)", zone0(r, c))
            z = at("ZoneMap", r, c)
            put("SeedMap", f"=IF({z}=0,0,IF({z}=StartZone,1,IF(COUNTIFS(ZoneMap,{z},Board,1)>0,1,0)))", seed0[r + 1][c + 1])
            block = f"{at('SeedMap', r - 1, c - 1)}:{at('SeedMap', r + 1, c + 1)}"
            mine = xl_rowcol_to_cell(TOP + r, LEFT + c)
            put("OpenMap", f"=IF({at('NumMap', r, c)}<0,0,IF(OR('{GAME}'!{mine}=1,SUM({block})>0),1,0))", open0(r, c))
            # 상태 코드: -1 판 밖, 0~8 숫자, 10 안 연 칸, 11 보류, 12 지뢰, 13 터진 지뢰, 14 잘못된 보류
            n, o = f"'{DATA}'!{at('NumMap', r, c)}", f"'{DATA}'!{at('OpenMap', r, c)}"
            ws.write_formula(TOP + r, CODE + c,
                             f"=IF({n}<0,-1,IF({o}=1,IF({n}=9,13,{n}),IF(Phase=3,IF({n}=9,IF({mine}=2,11,12),IF({mine}=2,14,10)),"
                             f"IF(AND(Phase=2,{n}=9),11,IF({mine}=2,11,10)))))",
                             None, num0(r, c) if num0(r, c) < 0 or open0(r, c) else 10)
    ws.set_column(CODE, CODE + COLS - 1, 5, None, {"hidden": True})
    code = xl_rowcol_to_cell(TOP, CODE)
    codes = {"boom": 13, "mine": 12, "wrong": 14, "flag": 11, "hidden": 10}
    book.board_rules(ws, lambda state: f"={code}={codes.get(state, state)}")
    ws.protect()

    for i, (n, z, s) in enumerate(b for pool_ in pools for b in pool_):
        pool.write_string(i, 0, n)
        pool.write_string(i, 1, z)
        pool.write_number(i, 2, s)

    book.report(report)
    book.help(guide, [
        ("하는 법", [
            ("1 입력", "그 칸을 확인합니다. 방향키로 옮겨 다니며 1 을 누르면 됩니다."),
            ("2 입력", f"지뢰라고 생각하는 칸에 보류 표시({FLAG})를 합니다. 0 을 입력하면 지워집니다."),
            ("Ctrl+Z", "지뢰를 밟았어도 되돌릴 수 있습니다."),
            ("새 판", "[판 비우기]를 클릭하고 0 을 입력한 뒤 Ctrl+Enter 를 누릅니다. 그다음 점검 번호를 바꿉니다."),
            ("보고서", "누가 오면 [보고서] 칸을 클릭하거나 Ctrl+PageDown 을 누르세요. Ctrl+PageUp 으로 돌아옵니다."),
        ]),
        RULES,
        ("알아두기", [
            ("판 개수", f"등급마다 {count}판이 들어 있습니다. 모두 찍지 않고 논리만으로 풀 수 있는 판입니다."),
            ("매크로", "이 파일에는 매크로가 없습니다. 수식과 조건부 서식만으로 움직입니다."),
            ("보고서 시트", "숫자는 전부 지어낸 예시입니다. 실제 업무 표로 바꿔 두면 더 자연스럽습니다."),
        ]),
    ])
    data.hide()
    pool.hide()
    wb.close()


if __name__ == "__main__":
    build_macro(OUT / "월간_리스크_점검표.xlsm")
    build_formula(OUT / "월간_리스크_점검표_매크로없음.xlsx")
    print("완료:", *(p.name for p in sorted(OUT.glob("*.xls*"))))
