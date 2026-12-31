# -*- coding: utf-8 -*-
"""[v28] 템플릿 헥사 메시 모핑 : 같은 절점/요소 번호로 설계 변형 메시를 만든다.

  python morph_mesh.py <템플릿 INP> <출력 폴더> --var 이름:bore=-1,od=0,length=0,arm=0 [--var ...]
  python morph_mesh.py <템플릿 INP> <출력 폴더> --demo        (보어/바깥지름/길이/팔 폭 예시 변형 6 개)

  bore   : 보어(코어 쪽) 반지름 변화 mm      od  : 바깥 반지름 변화 mm
  length : 축 방향 길이 변화 mm (양 끝 립은 모양 그대로 이동)   arm : 팔 각도 폭 변화 deg
  --axis X|Y|Z (기본: 메시에서 자동), --center a,b (기본: 0,0)

출력 : <이름>_hm.inp (템플릿과 같은 번호), morph_report.txt (치수, 품질 전/후), morph_overview.png
모든 변형 메시는 절점/요소 수와 연결이 템플릿과 같다 -> 모핑 학습 데이터로 바로 쓸 수 있다.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from core import grid_hex as gh  # noqa: E402
from core import morph as mp  # noqa: E402
from core.inp_writer import fnum  # noqa: E402

DEMO = [("T0_template", {}),
        ("V1_bore_m1", {"bore": -1.0}),
        ("V2_od_p1", {"od": 1.0}),
        ("V3_len_m6", {"length": -6.0}),
        ("V4_arm_p6", {"arm": 6.0}),
        ("V5_mix", {"bore": 0.5, "od": -0.8, "length": 4.0, "arm": -4.0})]


def read_mesh(path):
    """*NODE / C3D8* *ELEMENT 를 읽는다. 반환 (ids, X, conn(인덱스), 원문 줄, 절점 줄 위치)"""
    lines = Path(path).read_text(encoding="utf-8", errors="ignore").splitlines()
    nid, xyz, where, elems = [], [], [], []
    mode = None
    for k, raw in enumerate(lines):
        s = raw.strip()
        if not s or s.startswith("**"):
            continue
        if s.startswith("*"):
            u = s.upper().replace(" ", "")
            if u.startswith("*NODE") and not any(w in u for w in ("OUTPUT", "PRINT", "FILE")):
                mode = "n"
            elif u.startswith("*ELEMENT") and "OUTPUT" not in u:
                mode = "e" if "TYPE=C3D8" in u else None
            else:
                mode = None
            continue
        t = [x for x in s.split(",") if x.strip()]
        if mode == "n":
            nid.append(int(t[0]))
            xyz.append([float(v) for v in t[1:4]])
            where.append(k)
        elif mode == "e" and len(t) >= 9:
            elems.append([int(v) for v in t[1:9]])
    nid = np.array(nid)
    idx = {n: i for i, n in enumerate(nid)}
    conn = np.array([[idx[n] for n in e] for e in elems])
    return nid, np.array(xyz), conn, lines, where


def write_mesh(path, lines, where, nid, X):
    out = list(lines)
    for k, n, (x, y, z) in zip(where, nid, X):
        out[k] = f"{int(n)}, {fnum(x, 8)}, {fnum(y, 8)}, {fnum(z, 8)}"
    Path(path).write_text("\n".join(out) + "\n", encoding="ascii")


def quality(X, C):
    P = X[C]
    sj = gh.hex_sj_coords(P)
    J = np.einsum("gak,naj->ngkj", gh._GDN, P)
    det = np.linalg.det(J)
    jr = det.min(1) / np.maximum(np.abs(det).max(1), 1e-30)
    return {"sj_min": round(float(sj.min()), 4), "sj_mean": round(float(sj.mean()), 4),
            "jac_min": round(float(jr.min()), 4), "jac_mean": round(float(jr.mean()), 4),
            "n_inverted": int((sj <= 0).sum()), "volume_mm3": round(float(gh.hex_volume(X, C).sum()), 1)}


def guess_axis(X, C):
    """보어가 뚫린 방향 = 그 축으로 내려다봤을 때 가운데가 비어 있는 축"""
    used = np.unique(C)
    best, ax = -1.0, 1
    for a in range(3):
        o = [k for k in range(3) if k != a]
        r = np.hypot(X[used, o[0]], X[used, o[1]])
        score = r.min() / max(r.max(), 1e-9)
        if score > best:
            best, ax = score, a
    return ax


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("template")
    ap.add_argument("out_dir")
    ap.add_argument("--var", action="append", default=[])
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--axis", default="auto")
    ap.add_argument("--center", default="0,0")
    a = ap.parse_args(argv)
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    nid, X, C, lines, where = read_mesh(a.template)
    ax = guess_axis(X, C) if a.axis == "auto" else mp.AXES[a.axis.upper()]
    center = tuple(float(v) for v in a.center.split(","))
    info = mp.detect(X, C, ax, center)
    q0 = quality(X, C)
    rep = [f"[모핑] 템플릿 {a.template}", f"  절점 {len(nid)}, 요소 {len(C)}, 축 {'XYZ'[ax]}, 중심 {center}",
           f"  보어 반지름 {info['r_in']:.3f}, 보어 고무층 바깥 {info['r_skin']:.2f}, 바깥 반지름 {info['r_out']:.3f}, "
           f"길이 {info['y_max'] - info['y_min']:.2f} mm",
           f"  창 중심 {info['windows_deg']} deg, 팔 중심 {info['arms_deg']} deg",
           f"  템플릿 품질 : {q0}", ""]
    variants = list(DEMO) if a.demo else []
    for v in a.var:
        name, _, spec = v.partition(":")
        variants.append((name, {k: float(x) for k, x in (kv.split("=") for kv in spec.split(",") if kv)}))
    results = []
    used = np.zeros(len(X), bool)
    used[np.unique(C)] = True          # 요소에 안 쓰인 절점 (LOAD_RP 같은 기준점) 은 옮기지 않음
    for name, prm in variants:
        try:
            X2, diag = mp.morph(X, info, **prm)
            X2[~used] = X[~used]
        except ValueError as e:
            rep.append(f"  {name}: 건너뜀 - {e}")
            continue
        q = quality(X2, C)
        info2 = mp.detect(X2, C, ax, center)
        f = out / f"{name}_hm.inp"
        write_mesh(f, lines, where, nid, X2)
        results.append({"name": name, "params": prm, "quality": q, "diag": diag, "file": str(f),
                        "r_in": round(info2["r_in"], 3), "r_out": round(info2["r_out"], 3),
                        "length": round(info2["y_max"] - info2["y_min"], 3), "X": X2})
        rep.append(f"  {name:14s} {json.dumps(prm)} -> 보어 r {info2['r_in']:.2f}, 바깥 r {info2['r_out']:.2f}, "
                   f"길이 {info2['y_max'] - info2['y_min']:.2f} | SJ 최소 {q['sj_min']} (템플릿 {q0['sj_min']}), "
                   f"Jacobian 최소 {q['jac_min']} 평균 {q['jac_mean']}, 뒤집힘 {q['n_inverted']}, 부피 {q['volume_mm3']}")
    rep.append("")
    rep.append(f"  모든 변형 메시 : 절점 {len(nid)}, 요소 {len(C)} (템플릿과 같은 번호와 연결)")
    (out / "morph_report.txt").write_text("\n".join(rep) + "\n", encoding="utf-8")
    print("\n".join(rep))
    json.dump([{k: v for k, v in r.items() if k != "X"} for r in results] + [{"template": a.template, "info": info,
               "quality": q0}], open(out / "morph_report.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    try:
        overview(out / "morph_overview.png", X, C, info, results)
    except Exception as e:      # 그림은 부가 기능
        print(f"[모핑] 그림 생략: {e}")
    return 0


def overview(path, X, C, info, results):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ax = info["axis"]
    o = [k for k in range(3) if k != ax]
    ymid = 0.5 * (info["y_min"] + info["y_max"])
    n = len(results)
    fig, axs = plt.subplots(2, n, figsize=(4.2 * n, 8.6))
    axs = np.atleast_2d(axs)
    if axs.shape[0] != 2:
        axs = axs.reshape(2, -1)
    P0 = gh.slice_polys(X, C, ax, ymid + 0.37)[0]
    side = o[0]
    for j, r in enumerate(results):
        X2 = r["X"]
        a1, a2 = axs[0, j], axs[1, j]
        for pg in P0:
            a1.plot(np.r_[pg[:, 0], pg[:1, 0]], np.r_[pg[:, 1], pg[:1, 1]], color="0.75", lw=0.3)
        polys, ids, oo = gh.slice_polys(X2, C, ax, ymid + 0.37)
        sj = gh.hex_sj_coords(X2[C])
        for pg, e in zip(polys, ids):
            col = (0.85, 0.15, 0.15) if sj[e] < 0.2 else (0.3, 0.55, 0.85)
            a1.fill(pg[:, 0], pg[:, 1], color=col, alpha=0.55, lw=0)
        a1.set_aspect("equal")
        a1.set_title(f"{r['name']}\n{r['params'] or 'template'}", fontsize=9)
        # 축을 지나는 단면 (축과 o[0] 평면)
        polys2, ids2, oo2 = gh.slice_polys(X2, C, o[1], 0.37)
        for pg in polys2:
            a2.fill(pg[:, 0], pg[:, 1], color=(0.3, 0.55, 0.85), alpha=0.6, ec=(0.1, 0.2, 0.4), lw=0.15)
        a2.set_aspect("equal")
        q = r["quality"]
        a2.set_title(f"SJ min {q['sj_min']}  Jac min {q['jac_min']}\nr_in {r['r_in']}  r_out {r['r_out']}  L {r['length']}",
                     fontsize=9)
    plt.tight_layout()
    plt.savefig(path, dpi=80)
    plt.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
