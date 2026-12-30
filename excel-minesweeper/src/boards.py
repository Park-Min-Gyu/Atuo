"""매크로 없는 버전에 넣을 '찍지 않아도 풀리는' 판을 만들어 boards.json 에 저장한다.

사용법: python boards.py
각 판은 (숫자판, 구역판, 시작 구역)으로 저장한다.
 - 숫자판: 칸마다 주변 지뢰 수 0~8, 지뢰는 9
 - 구역판: 0 이 서로 이어진 구역의 번호를 문자로 (구역 1 = 'A'), 0 이 아니면 '@'
"""
import json
import random
from pathlib import Path

LEVELS = [(9, 9, 10), (16, 16, 40), (16, 30, 99)]
COUNT = 200
OUT = Path(__file__).with_name("boards.json")


def neighbours(rows, cols):
    return [[nr * cols + nc
             for nr in range(max(0, r - 1), min(rows, r + 2))
             for nc in range(max(0, c - 1), min(cols, c + 2)) if (nr, nc) != (r, c)]
            for r in range(rows) for c in range(cols)]


def flood(start, nums, near):
    seen, stack = {start}, [start]
    while stack:
        cell = stack.pop()
        if nums[cell] == 0:
            for n in near[cell]:
                if n not in seen:
                    seen.add(n)
                    stack.append(n)
    return seen


def solvable(nums, near, mines, start):
    """논리만으로 끝까지 풀리면 True. 추측은 하지 않는다."""
    size = len(nums)
    opened, flagged = set(), set()
    to_open = {start}
    while True:
        for cell in to_open:
            if cell not in opened:
                assert nums[cell] != 9
                opened |= flood(cell, nums, near)
        if len(opened) == size - mines:
            return True
        rules = {}
        for cell in opened:
            if nums[cell]:
                hidden = [n for n in near[cell] if n not in opened and n not in flagged]
                if hidden:
                    mask = sum(1 << n for n in hidden)
                    rules[mask] = nums[cell] - sum(n in flagged for n in near[cell])
        rest = [n for n in range(size) if n not in opened and n not in flagged]
        if len(rest) <= 60:  # 막판에는 남은 지뢰 수도 단서가 된다
            rules[sum(1 << n for n in rest)] = mines - len(flagged)
        safe = mined = 0
        items = list(rules.items())
        for mask, n in items:
            if n == 0:
                safe |= mask
            elif n == mask.bit_count():
                mined |= mask
        if not safe and not mined:
            for i, (a, na) in enumerate(items):
                for b, nb in items[i + 1:]:
                    if a & b:
                        only_a, only_b = a & ~b, b & ~a
                        if na - nb == only_a.bit_count():
                            mined |= only_a
                            safe |= only_b
                        if nb - na == only_b.bit_count():
                            mined |= only_b
                            safe |= only_a
        if not safe and not mined:
            return False
        to_open = {n for n in rest if safe >> n & 1}
        flagged |= {n for n in rest if mined >> n & 1}


def make(rows, cols, mines, rng, near):
    size = rows * cols
    while True:
        start = rng.randrange(size)
        banned = {start, *near[start]}
        laid = set(rng.sample([n for n in range(size) if n not in banned], mines))
        nums = [9 if n in laid else sum(m in laid for m in near[n]) for n in range(size)]
        if solvable(nums, near, mines, start):
            break
    zones, count = [0] * size, 0
    for cell in range(size):
        if nums[cell] == 0 and not zones[cell]:
            count += 1
            for n in flood(cell, nums, near):
                if nums[n] == 0:
                    zones[n] = count
    return ["".join(map(str, nums)), "".join(chr(64 + z) for z in zones), zones[start]]


if __name__ == "__main__":
    result = []
    for rows, cols, mines in LEVELS:
        rng, near = random.Random(20270101 + mines), neighbours(rows, cols)
        result.append([make(rows, cols, mines, rng, near) for _ in range(COUNT)])
        print(rows, cols, mines, "완료", flush=True)
    OUT.write_text(json.dumps(result, separators=(",", ":")), encoding="ascii")
