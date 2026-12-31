# -*- coding: utf-8 -*-
"""
grid_hex.py : [v30] 블록으로 나누지 않은 임의 형상을 순수 헥사로 자동 메시 - 전체 순서와 검사

  python core/grid_hex.py <형상.stp> <출력.inp> [요소크기mm=2.0] [그림.png] [옵션 json]

왜 필요한가
  YL_HEX_V6 (HyperMesh SolidMap) 는 '매핑 가능한' 솔리드만 헥사로 만든다. 공극·필렛이 많은 부싱 솔리드는
  통째로는 매핑이 안 되어 헥사 0 개로 끝난다 (사람이 HyperMesh 에서 블록으로 잘라 줘야 함).
  이 모듈은 자르지 않고 헥사를 만든다. 사면체는 전혀 쓰지 않는다.

순서 (단계마다 파일 하나)
  1) hex_cad.py      CAD -> 삼각형 표면, 날카로운 모서리선, 층을 쌓을 축 (보어 방향)
  2) hex_section.py  축 방향에서 내려다본 단면을 반듯한 사각형으로 나누기 (대칭 형상이면 정확히 대칭)
  3) hex_stack.py    단면을 층층이 쌓고, 형상 안에 든 칸만 골라, 겉면에 헥사를 한 겹 씌워 CAD 에 붙이기
  4) hex_relax.py    절점을 한꺼번에 움직여 요소 모양을 고르게 펴기 (겉면 절점은 CAD 위에서만 움직임)
  5) 이 파일         검사 : 뒤집힌 요소, 부피, 메시에서 빠진 CAD 면, 관통 구멍 수
                     통과 못 하면 조건을 바꿔 다시 (ATTEMPTS), 끝까지 안 되면 v28.7 방식 (grid_hex_v28.py)
                     [v30] 통과했어도 최소 품질이 0.5 보다 낮으면 두 번까지 더 해 보고 가장 좋은 것을 쓴다

여기서 쓰는 INP 에는 절점과 요소만 있다. INNER / OUTER / LOAD_RP 는 바로 다음에 파이프라인이 넣는다 (model_sets.py).
마지막 줄에 'GRIDHEX_RESULT {json}' 을 출력한다 (runners.run_grid_hex 가 읽음).
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path

import numpy as np

if str(Path(__file__).resolve().parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import hex_cad, hex_relax, hex_section, hex_stack  # noqa: E402
from core.hex_cad import GRID_EXT  # noqa: E402,F401  (runners.py 가 씀)
from core.hex_tools import (HEX_EDGES, _GDN, hex_sj, hex_sj_coords, hex_shape_coords, hex_volume,  # noqa: E402,F401
                            save_picture, slice_polys, tunnels, write_inp)      # morph_mesh.py 도 여기서 가져다 씀

# 메시 모양을 바꾸는 개정 표시. 앞 숫자(v30)가 다른 예전 자동 헥사 메시는 --remesh-hex 일 때 다시 만든다
GRIDHEX_STYLE = "v30.0"
GMSH_INSTALL = "python -m pip install -U gmsh"

DEFAULTS = {
    "deflection": 0.02,          # CAD 를 삼각형으로 바꿀 때 허용 오차 (mm)
    "angular": 0.25,             #   "      각도 허용 (rad)
    "feature_angle": 30.0,       # 이 각도(도)보다 크게 꺾이는 모서리만 날카로운 모서리로 유지
    "section_size_factor": 2.0,  # 단면 요소 크기 배율. 작을수록 촘촘함 (1.6 이면 요소 수 약 1.2 배)
    "round_deg": 30.0,           # 단면의 둥근 곳에서 요소 변 하나가 도는 각도의 한도 (도). 30 = 90 도 필렛에 요소 3 개쯤 (20~60)
    "fine_mm": 1.0,              # 둥근 면(필렛, 모따기)이 있는 높이 구간의 층 두께 (mm). 0 이면 끔
    "fine_max_cover": 0.65,      # 그 구간이 전체 길이에서 이 비율을 넘으면 쓰지 않음 (요소 수가 너무 늘어남)
    "pillow_frac": 0.4,          # 겉면 경계층 두께 (요소크기 배수)
    "step_smooth": 0.1,          # 칸을 고를 때 계단을 매끈하게 하는 세기 (요소크기 배수). 0 이면 칸마다 따로 반올림
    "max_attempts": 8,
    "sj_accept": 0.2,            # 최소 scaled Jacobian 이 이 이상이면 통과
    "sj_good": 0.5,              # 통과했어도 이보다 낮으면 조건을 바꿔 두 번까지 더 해 보고 가장 좋은 것을 씀 (0 이면 끔)
    "sj_fail": 0.02,             # 가장 좋은 시도도 이 이하면 실패 (Abaqus 가 거부할 수준)
    "method": "auto",            # "v28" 이면 예전 방식만 씀
    "elem_type": "C3D8RH",       # INP 에 적을 요소 타입 (파이프라인은 config 의 mesh.hex_elem_type 을 넘겨줌)
}

# 시도 순서. walls : 끝 쪽에만 있는 얇은 살의 벽에도 요소 줄을 맞춤, section : 몇 번째로 좋은 단면을 쓸지,
#             soft : 오목한 모서리를 둥글게 지나갈지 (기본은 오목 모서리가 있으면 둥글게),
#             size : 단면 요소 크기 배율, fill : 칸이 형상 안에 이만큼 들어야 남김
ATTEMPTS = [{}, {"walls": True}, {"section": 1}, {"soft": False}, {"size": 0.8}, {"fill": 0.6}, {"size": 0.8, "soft": False},
            {"size": 0.65}]


class NotForThisShape(Exception):
    """이 형상에는 해당 없는 시도 조건"""


class Sections:
    """단면 (사각형 메시) 후보. 크기 배율마다 한 번만 만든다"""

    def __init__(self, geo, h, opts, log):
        self.geo, self.h, self.log, self.made = geo, h, log, {}
        self.density = 0.75 * float(opts["section_size_factor"])
        self.round_deg = min(max(float(opts["round_deg"]), 20.0), 60.0)
        self.regions, self.shadow = hex_section.outline(geo)
        self.lines, self.more = hex_section.guide_lines(geo, self.regions, self.shadow), None
        log(f"단면 윤곽 {len(self.regions)}개 (구멍 {sum(len(holes) for _, holes in self.regions)}개), 안내선 {len(self.lines)}개")

    def get(self, size, rank, walls=False):
        """크기 배율 size 의 단면 중 rank 번째로 좋은 것. walls : 끝 쪽에만 있는 얇은 살의 벽에도 요소 줄을 맞춤"""
        if walls and self.more is None:
            self.more = hex_section.end_walls(self.geo, self.regions, self.shadow, self.lines)
            self.log(f"끝 쪽에만 있는 얇은 살의 벽 {len(self.more)}개")
        if walls and not self.more:
            raise NotForThisShape("끝 쪽에만 있는 얇은 살이 없음")
        if (size, walls) not in self.made:
            xy = [k for k in range(3) if k != self.geo.axis]
            mid = 0.5 * (self.geo.lo + self.geo.hi)
            mid[np.abs(mid) < 0.01 * self.h] = 0.0         # 원점 대칭으로 그린 CAD 는 정확히 원점을 대칭 중심으로
            self.made[size, walls] = hex_section.best_sections(
                self.regions, self.lines, self.h, self.density * size, [mid[xy], self.geo.center[xy]], self.log,
                round_deg=self.round_deg, must=self.more if walls else ())
        if rank >= len(self.made[size, walls]):
            raise NotForThisShape(f"단면이 {len(self.made[size, walls])}가지뿐임")
        return self.made[size, walls][rank]


def _fine_ranges(geo, h, opts, log):
    """둥근 면이 있어 층을 얇게 할 높이 구간. 거의 전체 길이라면 쓰지 않는다"""
    fine, ax = float(opts["fine_mm"] or 0.0), geo.axis
    if not 0 < fine < h:
        return []
    ranges = hex_cad.curved_axial_ranges(geo.V, geo.F, ax, h)
    part = sum(max(0.0, min(b, geo.hi[ax]) - max(a, geo.lo[ax])) for a, b in ranges) / (geo.hi[ax] - geo.lo[ax])
    if part > float(opts["fine_max_cover"]):
        log(f"둥근 면 구간이 길이의 {100 * part:.0f} % -> 얇은 층은 쓰지 않음 (요소 수가 너무 늘어남)")
        return []
    if ranges:
        log(f"둥근 면 구간 {[(round(a, 1), round(b, 1)) for a, b in ranges]} 은 층 두께 {fine:g} mm")
    return ranges


def _build(geo, sec, fine, soft, fill, h, opts, log):
    """메시 하나 : 단면 -> 쌓기 -> 경계층 -> 펴기 -> 검사"""
    ax, X2, Q2 = geo.axis, sec["X"], sec["Q"]
    levels = hex_stack.axis_nodes(geo.lo[ax], geo.hi[ax], geo.planes, h, fine, float(opts["fine_mm"] or 0.0))
    frac, wall, bad_rays = hex_stack.column_fractions(geo, X2, Q2, levels)
    images = hex_stack.mirror_images(X2, Q2, sec["center"], levels)
    sel, added, dropped, n_sym = hex_stack.choose_cells(frac, wall, fill, X2, Q2, levels, images, float(opts["step_smooth"]) * h)
    X, conn, quads, qn, ids = hex_stack.build_columns(sel, X2, Q2, levels, ax)
    n_cell, far = len(conn), hex_stack.end_distance(sel, Q2, ids)
    X, conn, bnd, root, first = hex_stack.wrap(X, conn, quads, qn, geo.surface(soft), h, float(opts["pillow_frac"]))
    log(f"칸 {n_cell}개 (층 {len(levels) - 1}개, 거울 대칭 {n_sym}방향) + 겉면 경계층 {len(conn) - n_cell}개")
    X, sj = hex_relax.relax(X, conn, bnd, h, (ax, first, far[root]), log=log)
    vol, (lost, gap, where) = float(hex_volume(X, conn).sum()), geo.missing(X, bnd.quads, 0.5 * h)
    return {"X": X, "conn": conn, "sj": sj, "quads": bnd.quads, "sj_min": float(sj.min()), "vol": vol,
            "vol_err": 100.0 * (vol - geo.volume) / geo.volume if geo.volume else 0.0,
            "lost": lost, "gap": gap, "where": where, "holes": tunnels(bnd.quads),
            "info": {"n_feature_nodes": int((bnd.cls == 1).sum()), "n_corner_nodes": int((bnd.cls == 2).sum()),
                     "cells_added_for_manifold": int(added), "cells_dropped_islands": int(dropped), "bad_rays": bad_rays,
                     "section_info": sec["info"], "mirror": n_sym}}


def _faults(r, geo, h, opts):
    """검사에서 걸린 것들 [(심각한지, 설명)]. 비어 있으면 통과"""
    out = []
    if r["sj_min"] <= opts["sj_fail"]:
        out.append((True, f"헥사 품질이 너무 나쁨 (최소 scaled Jacobian {r['sj_min']:.3f}, 0 이하 {int((r['sj'] <= 0).sum())}개, "
                          f"Abaqus 가 거부할 수 있음)"))
    elif r["sj_min"] < opts["sj_accept"]:
        out.append((False, f"최소 scaled Jacobian {r['sj_min']:.3f} < {opts['sj_accept']}"))
    if abs(r["vol_err"]) > 2.0:
        out.append((abs(r["vol_err"]) > 10.0, f"CAD 대비 부피 오차 {r['vol_err']:.2f} %"))
    if r["lost"] > 0.5 * h * h:
        p = r["where"]
        out.append((False, f"CAD 면 {r['lost']:.0f} mm2 가 메시에서 {0.5 * h:g} mm 넘게 떨어져 있음 "
                           f"(가장 먼 곳 {r['gap']:.1f} mm, 위치 ({p[0]:.1f}, {p[1]:.1f}, {p[2]:.1f}))"))
    if geo.holes is not None and r["holes"] != geo.holes:
        out.append((False, f"관통 구멍 수가 다름 (CAD {geo.holes}개, 메시 {r['holes']}개)"))
    return out


def _rank(r):
    """시도끼리 비교 (클수록 좋음) : 심각한 문제 없음 -> 걸린 것 없음 -> 빠진 면이 적음
    -> 최소 SJ 가 높고 0.5 보다 낮은 요소가 적음 (1 % 있으면 최소 SJ 0.5 만큼 깎음)"""
    return (not any(bad for bad, _ in r["faults"]), not r["faults"], -round(r["lost"] / 5.0),
            r["sj_min"] - 50.0 * float((r["sj"] < 0.5).mean()))


def _try_all(geo, h, opts, log):
    """조건을 바꿔 가며 통과할 때까지, 통과해도 품질이 아쉬우면 두 번까지 더.
    반환 (가장 좋은 결과 또는 None, 시도 기록, 단면 묶음, 얇은 층 구간)"""
    best, tried, secs, fine, more = None, [], Sections(geo, h, opts, log), _fine_ranges(geo, h, opts, log), 2
    todo = [a for a in ATTEMPTS if geo.has_concave or "soft" not in a][:int(opts["max_attempts"])]
    for k, att in enumerate(todo, 1):
        t, passed = time.time(), best is not None and not best["faults"]
        if passed and (best["sj_min"] >= opts["sj_good"] or more <= 0):
            break
        try:
            sec = secs.get(att.get("size", 1.0), att.get("section", 0), att.get("walls", False))
            r = _build(geo, sec, fine, att.get("soft", geo.has_concave), att.get("fill", 0.5), h, opts, log)
        except NotForThisShape as e:
            log(f"시도 {k} {att} 건너뜀: {e}")
            continue
        except Exception as e:                             # 안 되는 조건은 기록만 하고 다음 시도로
            log(f"시도 {k} {att or '(기본)'} 실패: {type(e).__name__}: {e}")
            tried.append({**att, "error": f"{type(e).__name__}: {e}"[:200]})
            continue
        r["faults"] = _faults(r, geo, h, opts)
        log(f"시도 {k} {att or '(기본)'}: 헥사 {len(r['conn'])}개, 최소 SJ {r['sj_min']:.3f}, 부피 오차 {r['vol_err']:.2f} %, "
            f"빠진 CAD 면 {r['lost']:.1f} mm2, 관통 구멍 {r['holes']}개 (CAD {geo.holes}개) -> "
            + ("통과" if not r["faults"] else "; ".join(m for _, m in r["faults"])) + f" ({time.time() - t:.0f}s)")
        if not r["faults"] and r["sj_min"] < opts["sj_good"] and more > 0 and k < len(todo):
            log(f"   통과했지만 최소 SJ 가 {opts['sj_good']:g} 보다 낮음 -> 조건을 바꿔 더 좋은 메시가 있는지 봄")
        tried.append({**att, "sj_min": round(r["sj_min"], 4), "n_hex": len(r["conn"]), "vol_err_pct": round(r["vol_err"], 2),
                      "lost_mm2": round(r["lost"], 1), "holes": r["holes"]})
        more -= int(passed)
        if best is None or _rank(r) > _rank(best):
            best = r
    return best, tried, secs, fine


def _old_method(src, out_inp, h, opts, png, best, why, tip, log):
    """예전 v28.7 방식으로 만들기. 새 방식 결과보다 나으면 그 결과 (이미 파일로 써 둔 상태), 아니면 None
    why : 새 방식을 못 쓴 까닭, tip : 사용자가 할 일 (없으면 빈 글)"""
    from core import grid_hex_v28
    mine = set(DEFAULTS) - {"feature_angle", "max_attempts", "section_size_factor", "fine_mm", "fine_max_cover"}
    log(f"{why} -> 예전 v28.7 방식으로 만듦 (10~30 분)")
    try:
        res = grid_hex_v28.mesh(src, out_inp, h, opts={k: v for k, v in opts.items() if k not in mine}, log=log, png=png)
    except Exception as e:
        log(f"v28.7 방식도 실패: {type(e).__name__}: {e}")
        return None
    if best is None or (res["ok"] and res["sj_min"] > best["sj_min"]):
        note = f"{why} -> 예전 v28.7 방식으로 만든 메시{tip}"
        return dict(res, mesher=GRIDHEX_STYLE, method="v28.7", warning="; ".join(filter(None, (note, res.get("warning")))))
    return None


def mesh(src, out_inp, h=2.0, opts=None, log=print, png=None) -> dict:
    """CAD 하나를 헥사 메시로 만들어 out_inp 에 쓰고 결과 요약(dict)을 돌려준다"""
    t0, opts = time.time(), {**DEFAULTS, **{k: v for k, v in (opts or {}).items() if v is not None}}
    best, tried, secs, fine = None, [], None, []
    geo, no_gmsh, why, tip = hex_cad.Geometry(src, h, opts, log), hex_section.gmsh_problem(), "새 방식이 통과하지 못함", ""
    if no_gmsh:
        why, tip = no_gmsh, f" (명령창에서 {GMSH_INSTALL} 를 실행한 뒤 remesh_hex.bat 으로 다시 만들 수 있음)"
    elif str(opts["method"]).lower() == "v28":
        why = "설정(hex_grid 의 method)이 v28"
    else:
        try:
            best, tried, secs, fine = _try_all(geo, h, opts, log)
        except Exception as e:                             # 단면을 만들지 못한 경우
            log(f"새 방식 실패: {type(e).__name__}: {e}")
            tried.append({"error": f"{type(e).__name__}: {e}"[:200]})
    if best is None or best["sj_min"] < 0.1 or any(bad for bad, _ in best["faults"]):
        old = _old_method(src, out_inp, h, opts, png, best, why, tip, log)
        if old is not None:
            if no_gmsh:                                    # gmsh 를 설치한 뒤 --remesh-hex 로 다시 만들어지게
                old["mesher"] = "v28.7"
            return dict(old, attempt=tried + old.get("attempt", []), elapsed_s=round(time.time() - t0, 1))
        if best is None:
            raise RuntimeError("모든 헥사 시도가 실패: " + "; ".join([why] + [t["error"] for t in tried if t.get("error")]))
    X, conn, sj, sharp = best["X"], best["conn"], best["sj"], geo.patches[0]
    a, b = np.array(HEX_EDGES).T
    edge = np.linalg.norm(X[conn[:, a]] - X[conn[:, b]], axis=2)
    res = {"ok": not any(bad for bad, _ in best["faults"]), "n_hex": len(conn), "n_node": len(X),
           "sj_min": round(best["sj_min"], 4), "sj_mean": round(float(sj.mean()), 4), "n_sj_lt_0p2": int((sj < 0.2).sum()),
           "n_sj_lt_0p1": int((sj < 0.1).sum()), "n_neg": int((sj <= 0).sum()), "edge_mean": round(float(edge.mean()), 3),
           "edge_min": round(float(edge.min()), 3), "edge_max": round(float(edge.max()), 3), "volume_mm3": round(best["vol"], 1),
           "cad_volume_mm3": round(geo.volume, 1) if geo.volume else None,
           "volume_err_pct": round(best["vol_err"], 2) if geo.volume else None,
           "lost_cad_mm2": round(best["lost"], 1), "max_gap_mm": round(best["gap"], 2), "holes": best["holes"], "cad_holes": geo.holes,
           "axis": "XYZ"[geo.axis], "method": "sweep", "section": "qqs+v30" + (f"+fine{opts['fine_mm']:g}" if fine else ""),
           "mesher": GRIDHEX_STYLE, "feature_walls": len(secs.lines), "fine_ranges": [[round(p, 2), round(q, 2)] for p, q in fine],
           "n_patch": sharp["n_patch"], "n_feature_edges": len(sharp["feat_v"]), **best["info"], "attempt": tried, "elem_size": h,
           "n_cad_face_skip": geo.n_skip, "other_solids_mm3": geo.others, "elapsed_s": round(time.time() - t0, 1)}
    serious, minor = ([m for bad, m in best["faults"] if bad is want] for want in (True, False))
    if serious:
        res["error"] = "; ".join(serious)
    if minor:
        res["warning"] = "; ".join(minor) + " -> mesh 폴더의 *_hexmesh.png 와 CAD 를 비교해 볼 것"
        log("주의: " + res["warning"])
    etype = str(opts["elem_type"])
    write_inp(out_inp, X, conn, etype, f"grid_hex (YL_AUTO {GRIDHEX_STYLE}, section {res['section']}): pure hexa {etype}, "
                                       f"size {h} mm, SJ min {res['sj_min']}, src {Path(src).name}")
    if png:
        try:
            save_picture(png, X, conn, best["quads"], sj, geo.axis,
                         f"{Path(src).name} : pure hexa {etype} {res['n_hex']} el, size {h} mm, "
                         f"SJ min {res['sj_min']}, volume error {res['volume_err_pct']} %", h=h)
        except Exception as e:                             # 그림 실패는 메시와 무관
            log(f"그림 저장 실패: {e}")
    return res


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    if os.name == "nt":      # gmsh 가 죽어도 Windows 오류 창이 떠서 자동화가 멈추지 않게 (꺼지면 runners.py 가 다시 실행)
        import ctypes
        ctypes.windll.kernel32.SetErrorMode(3)
    h = float(argv[3]) if len(argv) > 3 else 2.0
    png = argv[4] if len(argv) > 4 and argv[4] else None
    opts = json.loads(argv[5]) if len(argv) > 5 and argv[5] else {}
    try:
        res = mesh(argv[1], argv[2], h, opts=opts, png=png, log=lambda s: print(s, flush=True))
    except Exception as e:
        traceback.print_exc()
        res = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    print("GRIDHEX_RESULT " + json.dumps(res, ensure_ascii=False), flush=True)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
