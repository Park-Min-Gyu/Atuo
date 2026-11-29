# -*- coding: utf-8 -*-
"""[v28.2] 모핑 형상별 설계 변수 + 해석 강성을 표 하나로 묶는다 (모핑 학습 데이터의 기본 형태).

  python morph_table.py <모핑 폴더> <결과 폴더>
      모핑 폴더 : morph_mesh.py 가 만든 폴더 (morph_report.json 이 있는 곳)
      결과 폴더 : run_pipeline.py 의 결과 폴더 (dataset/summary.csv 가 있는 곳)

출력 : <결과 폴더>/morph_table.csv  (형상 1 개 = 1 줄 : 이름, bore, od, length, arm, 메시 품질, K_X/K_Y/K_Z ...)
       화면에는 템플릿 대비 변화율(%)도 같이 보여 준다.
"""
import csv
import json
import re
import sys
from pathlib import Path

VARS = ("bore", "od", "length", "arm")


def safe(s):
    s = re.sub(r"[^A-Za-z0-9_]", "_", s)
    return s


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    mdir, wdir = Path(argv[0]), Path(argv[1])
    rep = json.loads((mdir / "morph_report.json").read_text(encoding="utf-8"))
    variants = [r for r in rep if "name" in r]
    summ = wdir / "dataset" / "summary.csv"
    rows = list(csv.DictReader(open(summ, encoding="utf-8-sig"))) if summ.exists() else []
    if not rows:
        print(f"[morph_table] {summ} 가 없거나 비어 있음 -> 해석이 끝난 뒤 다시 실행하세요")
    # 모델 이름 -> {(스웨징, 방향, 부호): K_secant}
    K = {}
    for r in rows:
        try:
            key = (float(r["swaging_mm"]), r["direction"], int(float(r["sign"])))
            K.setdefault(r["model"], {})[key] = (float(r["K_secant"]) if r.get("K_secant") not in (None, "") else None,
                                                 r.get("status", ""))
        except (KeyError, ValueError):
            continue
    keys = sorted({k for d in K.values() for k in d})
    head = ["name", *VARS, "sj_min", "jac_mean", "n_inverted"] + \
           [f"K_{d}{'' if s > 0 else '-'}_SW{sw:g}" for sw, d, s in keys] + ["status"]
    out, table = [], []
    for v in variants:
        model = None
        for cand in (safe(v["name"] + "_hm"), safe(v["name"])):
            if cand in K:
                model = cand
                break
        q = v.get("quality", {})
        kv = [K.get(model, {}).get(k, (None, ""))[0] for k in keys]
        st = sorted({K.get(model, {}).get(k, (None, "없음"))[1] for k in keys}) if model else ["해석 결과 없음"]
        row = [v["name"], *[v["params"].get(x, 0.0) for x in VARS], q.get("sj_min"), q.get("jac_mean"),
               q.get("n_inverted")] + kv + ["/".join(s for s in st if s)]
        out.append(row)
        table.append((v["name"], v["params"], kv))
    of = wdir / "morph_table.csv"
    with open(of, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(head)
        w.writerows(out)
    # 화면 표
    base = table[0][2] if table else []
    print(f"[morph_table] {len(out)} 형상 -> {of}")
    print(f"{'형상':14s} {'변수':40s} " + " ".join(f"{h[2:]:>16s}" for h in head[8:-1]))
    for name, prm, kv in table:
        cells = []
        for j, k in enumerate(kv):
            if k is None:
                cells.append(f"{'-':>16s}")
            elif base and base[j]:
                cells.append(f"{k:.1f} ({100 * (k / base[j] - 1):+.1f}%)".rjust(16))
            else:
                cells.append(f"{k:16.1f}")
        print(f"{name:14s} {json.dumps(prm):40s} " + " ".join(cells))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
