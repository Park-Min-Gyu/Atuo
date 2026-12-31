# -*- coding: utf-8 -*-
"""
model_sets.py : [v30] INNER / OUTER / LOAD_RP 를 자동으로 정해서 메시 INP 에 바로 넣기

왜 만들었나
  v29 까지 mesh/<모델>_hm.inp 에는 절점과 요소만 있었다. 세트는 해석 직전에 만드는 run/<모델>_mesh.inp 에만 들어가서,
  _hm.inp 를 열거나 그대로 돌리면 INNER, OUTER, LOAD_RP 가 없었다.
  이제 메시가 만들어지는 즉시 같은 파일에 세트를 넣는다 (put_sets). 해석도 그 파일의 세트를 그대로 쓴다.

순서 (prepare)
  1) INP 읽기, 메시 검사와 보정
  2) 1/2, 1/4 로 잘라 그린 모델이면 거울로 펼쳐 온전한 부싱으로                       partial_model.py
  3) 보어 축을 +Y 로 돌리고 보어 중심을 (0,0,0) 으로 옮김 -> LOAD_RP 자리               shape_general.py
  4) INNER = 보어 벽의 절점, OUTER = 바깥 슬리브가 닿는 면의 절점                        shape_general.py
  5) 파일에 세트가 이미 있으면 (모핑한 INP, 직접 고친 INP) 자동으로 고른 것 대신 그것을 씀
다 쓴 뒤에는 파일을 처음부터 다시 읽어 세트 세 개가 맞게 들어갔는지 확인한다 (inp_check.check_sets).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from core import inp_check, inp_mesh, inp_writer, partial_model, results, shape_general

MARK = "YL_AUTO_SETS "       # 세트를 넣은 파일의 머리 주석에 이 글과 기록(JSON) 을 한 줄로 적어 둔다
REVISION = 1                 # 세트를 고르는 방법을 바꾸면 올린다 -> 이미 있는 파일의 세트도 다시 만든다


@dataclass
class Model:
    mesh: inp_mesh.Mesh
    sets: inp_mesh.SetResult
    axis: dict               # 축 회전, 원점 이동
    components: dict         # 떨어진 조각을 뺐으면 그 내용
    repair: dict             # 납작한 Tetra 보정
    note: dict               # 파일 머리에 적는 기록 (CAD 에서 어떻게 바뀌었는지, 스웨징 방향)


def file_sha(path) -> str:
    try:
        return hashlib.sha1(Path(path).read_bytes()).hexdigest()[:16]
    except OSError:
        return ""


def read_note(path) -> dict:
    """세트를 넣어 둔 파일이면 머리에 적힌 기록, 아니면 {}"""
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            for _, line in zip(range(30), f):
                if MARK in line:
                    return json.loads(line.split(MARK, 1)[1])
    except (OSError, ValueError):
        pass
    return {}


def read_record(mesh_dir, name) -> dict:
    """mesh/<모델>_sets.json (없으면 {})"""
    try:
        return json.loads((Path(mesh_dir) / f"{name}_sets.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def keep_edited(inp, name, source_sha="", say=print):
    """메시 INP 를 새로 쓰기 전에, 사람이 고쳐 저장한 파일로 보이면 사본을 남긴다 (mesh/<모델>_hm_edited_날짜.inp).
    우리가 쓴 그대로거나 (기록의 지문), 모델 파일과 같거나, 메셔가 만든 뒤로 손대지 않은 파일 (hm_status.txt 보다 앞섬) 이면 안 남김"""
    inp, status = Path(inp), Path(inp).with_name("hm_status.txt")
    sha = file_sha(inp)
    if not sha or sha in (read_record(inp.parent, name).get("file_sha"), source_sha):
        return
    if status.exists() and inp.stat().st_mtime <= status.stat().st_mtime + 10:
        return
    copy = inp.with_name(f"{name}_hm_edited_{time.strftime('%m%d_%H%M%S')}.inp")
    shutil.copy2(inp, copy)
    say(f"{inp.name} 은 사람이 고쳐 저장한 파일로 보여, 새로 쓰기 전에 사본을 남김 -> mesh/{copy.name}")


# ---------------------------------------------------------------------------
# 메시 읽기 -> 세트 고르기
# ---------------------------------------------------------------------------
def _repair_tets(mesh) -> dict:
    """[v14] 납작한 Tetra 보정 (발산의 주원인)"""
    out = inp_mesh.improve_tet_quality(mesh)
    n_del = inp_mesh.remove_surface_slivers(mesh)
    if n_del:
        inp_mesh.keep_largest_component(mesh)
        r2 = inp_mesh.improve_tet_quality(mesh)
        out.update({k: r2[k] for k in r2 if k.endswith("_after") or k == "n_all_surface_slivers"})
        out["nodes_moved"] = out.get("nodes_moved", 0) + r2.get("nodes_moved", 0)
    out["surface_slivers_deleted"] = n_del
    return out


def _use_file_sets(mesh, sets, say):
    """[v28] 파일에 INNER/OUTER (또는 연구실 이름 rp_node/sw) 절점 세트가 있으면 자동으로 고른 것 대신 그것을 쓴다.
    모핑으로 만든 형상들이 템플릿과 똑같은 경계조건 절점을 쓰게 하려는 것이다. 스웨징은 반경 방향"""
    ns = mesh.nsets or {}
    pair = next(((a, b) for a, b in (("INNER", "OUTER"), ("RP_NODE", "SW")) if ns.get(a) and ns.get(b)), None)
    if pair is None:
        return
    idx = {int(n): i for i, n in enumerate(mesh.node_ids)}
    inner, outer = (np.array(sorted({idx[n] for n in ns[k] if n in idx}), dtype=np.int64) for k in pair)
    if len(inner) < 3 or len(outer) < 3 or np.intersect1d(inner, outer).size:
        say(f"파일의 세트 {pair} 를 쓸 수 없어 자동으로 고른 세트를 씀 (절점 수 {len(inner)}/{len(outer)} 또는 겹침)")
        return
    if np.array_equal(inner, np.sort(sets.inner)) and np.array_equal(outer, np.sort(sets.outer)):
        return                                                     # 자동으로 고른 것과 같음 (스웨징 방향도 그대로)
    xo, auto = mesh.xyz[outer], (len(sets.inner), len(sets.outer))
    r = np.maximum(np.hypot(xo[:, 0], xo[:, 2]), 1e-12)
    sets.inner, sets.outer, sets.outer_dir = inner, outer, np.c_[xo[:, 0] / r, xo[:, 2] / r]
    sets.info.update({"inner_nodes": int(len(inner)), "outer_nodes": int(len(outer)), "swage_direction": "radial",
                      "sets_source": f"model INP ({pair[0]}/{pair[1]})", "auto_sets_nodes": list(auto)})
    say(f"INNER/OUTER 를 파일의 세트 {pair[0]}/{pair[1]} 로 사용 ({len(inner)}/{len(outer)} 절점, "
        f"자동으로 고르면 {auto[0]}/{auto[1]})")


def prepare(src, geom: dict, mesh_cfg: dict, say=print, hex_only=False, use_file_sets=True) -> Model:
    """메시 INP 하나를 해석에 쓸 수 있는 모델로 : 검사와 보정, 축과 원점, INNER / OUTER
    geom, mesh_cfg : config 의 geometry, mesh 항목. hex_only : 헥사가 아니면 오류"""
    note = read_note(src)
    mesh = inp_mesh.read_inp_mesh(src, geom.get("elsets"))
    hexa = mesh.family == "hex8"
    if hex_only and not hexa:
        raise ValueError(f"헥사 전용 모드(hypermesh.engine = hex)인데 메시가 헥사가 아닙니다 ({mesh.family}, {Path(src).name}). "
                         f"헥사 메시만 해석합니다 -> models 폴더의 이 모델이 Tetra .inp 라면 헥사 .inp 로 바꾸거나 빼 주세요")
    need = int(mesh_cfg.get("min_elems", 50))
    inp_mesh.check_mesh_sane(mesh, need)
    comp = inp_mesh.keep_largest_component(mesh)
    if comp.get("warning"):
        say(f"WARNING {comp['warning']}")
    inp_mesh.check_mesh_sane(mesh, need)
    if mesh.family == "tet4" and mesh_cfg.get("upgrade_tet4", True):
        inp_mesh.upgrade_tet4_to_tet10(mesh)
    inp_mesh.fix_tet10_midside_order(mesh)
    inp_mesh.fix_orientation(mesh)
    repair = _repair_tets(mesh) if mesh_cfg.get("repair_quality", True) and not hexa else {}

    axis, by_radius = geom.get("axis", "auto"), geom.get("inner_r_max") is not None or geom.get("outer_r_min") is not None
    general = str(geom.get("shape_mode", "general")).lower() == "general" and not by_radius      # 반경을 직접 적은 모델은 예전 원통 방식
    center = geom.get("center", "auto" if general else "none")
    part = {}
    if note:                                                       # 이미 축과 원점을 맞춰 둔 파일 -> 다시 돌리거나 옮기지 않음
        axis, center = "Y", "none"
    elif hexa and str(geom.get("partial_model", "mirror")).lower() == "mirror":
        part = partial_model.complete(mesh, axis)
        if part:
            axis = part["axis"]
            say(f"CAD 가 {part['part']} 모델이라 거울로 펼쳐 온전한 부싱으로 만듦 (요소 {part['elems_before']:,} -> "
                f"{part['elems_after']:,}개)")
    if general:
        # [v12] 임의 형상 : 관통 구멍으로 축 / 원점(0,0,0) / INNER / OUTER 를 정함
        ax, sets = shape_general.setup_general(
            mesh, axis, center, geom.get("normal_cos_min", 0.6), geom.get("inner_tol_mm", 0.5), geom.get("outer_tol_mm", 0.5),
            geom.get("inner_mode", "connected"), geom.get("swage_mode", "auto"), geom.get("outer_mode", "hull"),
            str(geom.get("outer_span", "sleeve")) if hexa else "all", 0.15 if hexa else 0.0)
    else:
        ax = inp_mesh.align_axis_to_y(mesh, axis, "none" if center == "auto" else center)
        sets = inp_mesh.classify_inner_outer(mesh, geom.get("normal_cos_min", 0.6), geom.get("inner_tol_mm", 0.5),
                                             geom.get("outer_tol_mm", 0.5), geom.get("inner_r_max"), geom.get("outer_r_min"),
                                             geom.get("inner_mode", "connected"), float(geom.get("connect_rmax_frac", 0.6)))
    if use_file_sets and geom.get("sets_from_inp", True):
        _use_file_sets(mesh, sets, say)
    if note:                                                       # CAD 에서 바뀐 내용은 처음 기록을 이어받음
        ax.update({"source_axis": note.get("axis", "Y"), "translated_by": note.get("shift", [0, 0, 0])})
    note = {"axis": ax["source_axis"], "shift": [round(float(v), 4) + 0.0 for v in ax.get("translated_by", (0, 0, 0))],
            "part": part.get("part") or note.get("part", "full"), "swage": sets.info.get("swage_direction", "radial"),
            "sets": "file" if sets.info.get("sets_source") else "auto"}
    return Model(mesh, sets, ax, comp, repair, note)


# ---------------------------------------------------------------------------
# 파일에 쓰기
# ---------------------------------------------------------------------------
def head_lines(md: Model, etype: str) -> list:
    """메시 INP 머리의 주석 (영문, 숫자만). 마지막 줄은 다시 읽을 때 쓰는 기록"""
    n, s = md.note, md.sets
    moved = ", ".join(f"{v:g}" for v in n["shift"])
    return ["YL_AUTO mesh + node sets INNER / OUTER / LOAD_RP (no material, no step)",
            f"element type {etype}, {len(md.mesh.conn)} elements, INNER {len(s.inner)} nodes, OUTER {len(s.outer)} nodes",
            f"LOAD_RP = node {int(md.mesh.node_ids.max()) + 1} at (0,0,0) = bore center, axis = +Y, radial plane = XZ",
            f"from CAD : axis {n['axis']} -> +Y, then moved by ({moved}) mm"
            + (f", {n['part']} CAD model mirrored to a full model" if n["part"] != "full" else ""),
            MARK + json.dumps(n)]


def put_sets(inp, name: str, geom: dict, mesh_cfg: dict, etype: str, aliases=True, say=print, source_sha="") -> dict:
    """메시 INP(mesh/<모델>_hm.inp) 에 INNER / OUTER / LOAD_RP 를 넣어 다시 쓴다. 이미 넣은 파일이면 그대로 둔다.
    반환 : 기록 (mesh/<모델>_sets.json 과 같음). 세트를 만들 수 없으면 ValueError, 그때 파일은 그대로다"""
    inp = Path(inp)
    rec, sha, rec_file = read_record(inp.parent, name), file_sha(inp), inp.with_name(f"{name}_sets.json")
    sig = hashlib.sha1(json.dumps([REVISION, geom, etype, bool(aliases)], sort_keys=True).encode()).hexdigest()[:16]
    mine = bool(sha) and rec.get("file_sha") == sha                # 세트를 넣은 뒤로 아무도 고치지 않은 파일
    if mine and rec.get("sig") == sig:
        return rec
    # 우리가 자동으로 넣은 세트면 설정이 바뀌었을 때 다시 고르고, 사람이 고친 파일이면 파일에 있는 세트를 쓴다
    md = prepare(inp, geom, mesh_cfg, say, hex_only=True, use_file_sets=not (mine and rec.get("sets") == "auto"))
    tmp = inp.with_name(f"{name}_hm.tmp")
    inp_writer.write_mesh_inp(tmp, md.mesh, md.sets, "abaqus", aliases, etype, head_lines(md, etype))
    chk = inp_check.check_sets(tmp)
    if not chk["ok"]:
        tmp.unlink()
        raise ValueError("세트 검사에서 걸림: " + " / ".join(chk["problems"]))
    keep_edited(inp, name, source_sha, say)
    try:
        os.replace(tmp, inp)
    except PermissionError:
        tmp.unlink()
        raise ValueError(f"{inp.name} 을 다른 프로그램이 열고 있어 세트를 넣지 못함 -> 그 프로그램을 닫고 다시 실행하세요") from None
    png = inp.with_name(f"{name}_SETS.png")
    try:
        results.plot_sets_3d(md.mesh, md.sets, png, f"{name}   {etype}")
    except Exception as e:                                         # 그림 실패는 해석과 무관
        say(f"세트 그림 생략: {type(e).__name__}: {e}")
    rec = {"file": inp.name, "file_sha": file_sha(inp), "source_sha": source_sha, "sig": sig, "etype": etype,
           "n_elem": len(md.mesh.conn), "inner": chk["inner"], "outer": chk["outer"], "rp_id": chk["rp_id"], **md.note,
           "warnings": md.sets.info.get("warnings", [])}
    rec_file.write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
    return dict(rec, new=True)
