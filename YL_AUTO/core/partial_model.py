# -*- coding: utf-8 -*-
"""
partial_model.py : [v30] 1/2, 1/4 로 잘라 그린 모델을 거울로 펼쳐 온전한 부싱으로

왜 필요한가
  INNER 는 '관통 구멍(보어)의 벽'으로 찾는다. 대칭이라고 1/4 만 그린 CAD 에는 뚫린 구멍이 없어서 INNER, OUTER,
  LOAD_RP 를 만들 수 없었다. 1/4 그대로는 스웨징한 뒤의 반경 방향(X, Z) 하중도 걸 수 없다.

방법
  1) 잘라 낸 면 후보 : 평평하고, 메시 전체가 그 한쪽에만 있는 겉면
  2) 후보 한 면 또는 서로 직각인 두 면으로 펼쳐 보고, 거울면이 지나는 자리에 관통 구멍이 생기는 것을 고른다
  3) 거울면 위의 절점은 양쪽이 함께 쓴다 -> 이어 붙인 틈이 없고, 메시도 정확히 대칭
"""
from __future__ import annotations

import numpy as np

from core import inp_mesh
from core.shape_general import _basis, _face_tris, _label_at, footprint, pick_bore

# 거울에 비치면 절점이 도는 방향이 반대가 되므로 순서를 바꿔 준다
MIRROR_ORDER = {"hex8": [0, 3, 2, 1, 4, 7, 6, 5], "tet4": [0, 2, 1, 3], "tet10": [0, 2, 1, 3, 6, 5, 4, 7, 9, 8]}


def cut_candidates(m, nrm, cen, area, tol=0.01):
    """잘라 낸 면 후보 [(바깥 법선, 원점까지 거리 d, 넓이)], 넓은 순. 면 위의 점은 n . x = d, 메시는 모두 n . x <= d"""
    from scipy.spatial import ConvexHull
    hull = ConvexHull(m.xyz[np.unique(m.conn)])
    eq = np.unique(np.round(hull.equations, 4), axis=0)            # 볼록 껍질의 면마다 (법선, -d)
    out = []
    for *n, c in eq:
        n = np.array(n) / np.linalg.norm(n)
        on = (np.abs(cen @ n + c) < tol) & (nrm @ n > 0.9999)
        a = float(area[on].sum())
        if a < max(9.0, 0.003 * area.sum()) or any(n @ q > 0.9999 for q, _, _ in out):
            continue
        n = (nrm[on] * area[on][:, None]).sum(0)
        n /= np.linalg.norm(n)
        out.append((n, float((cen[on] @ n * area[on]).sum() / a), a))
    return sorted(out, key=lambda t: -t[2])[:8]


def _view(tri, axis, n_cell=300):
    """축 방향 그림자 : (축에 수직인 두 방향, 그림자, 그림자와 구멍을 채운 넓이 / 볼록 껍질 넓이)"""
    from scipy.spatial import ConvexHull
    u, _, v = _basis(axis)
    p = np.stack([tri @ u, tri @ v], axis=2)
    fp = footprint(p, max(float(np.ptp(p.reshape(-1, 2), axis=0).max()) / n_cell, 1e-6))
    full, hull = fp["area"] + sum(h["area"] for h in fp["holes"]), ConvexHull(p.reshape(-1, 2))
    return (u, v), fp, full / hull.volume, hull.points[hull.vertices]


def _whole(bore, fill, rim):
    """온전한 모델임이 분명한지 : 바깥 윤곽(rim)이 거의 볼록하거나, 보어 중심에서 봤을 때 마주 보는 쪽까지의 거리가 같음"""
    t = np.linspace(0.0, np.pi, 19)[:-1]
    far = (rim - bore["centroid"]) @ np.stack([np.cos(t), np.sin(t)])
    a, b = far.max(0), -far.min(0)
    return fill > 0.95 or bool((np.abs(a - b) < 0.05 * np.maximum(a, b)).all())


def _reflect(P, plane):
    n, d = plane[:2]
    return P - 2.0 * (P @ n - d)[..., None] * n


def _try_planes(tri, planes, axis):
    """planes 로 펼쳤을 때 거울면이 지나는 자리에 관통 구멍이 있으면 {구멍 넓이, 채움 비율}, 없으면 None"""
    for p in planes:
        tri = np.concatenate([tri, _reflect(tri, p)])
    (u, v), fp, fill, _ = _view(tri, axis)
    A = np.array([[p[0] @ u, p[0] @ v] for p in planes])
    b = np.array([p[1] for p in planes])
    best = None
    for h in fp["holes"]:
        c = h["centroid"]
        q = c - np.linalg.lstsq(A, A @ c - b, rcond=None)[0]                    # 구멍 가운데에서 가장 가까운 거울면 위의 점
        if np.linalg.norm(q - c) < 3 * fp["cell"] and _label_at(fp, q[None])[0] == h["label"] \
                and (best is None or h["area"] > best["hole"]):
            best = {"hole": h["area"], "fill": fill}
    return best


def find_cut(m, axis="auto"):
    """온전한 모델이면 None, 잘라 그린 모델이면 {planes, axis, hole, fill}"""
    faces, nrm, cen, area = inp_mesh.boundary_faces(m)
    tri = m.xyz[_face_tris(faces, m.family)]
    xyz = dict(zip("XYZ", np.eye(3)))
    named = [xyz[axis.upper()]] if axis.upper() in xyz else list(xyz.values())
    # 지금 모양 그대로 보어가 있는지
    now = None
    for a in named:
        _, fp, fill, rim = _view(tri, a)
        bore = pick_bore(fp)
        if bore is not None and _whole(bore, fill, rim):
            return None
        if bore is not None and (now is None or bore["area"] > now["hole"]):
            now = {"hole": bore["area"], "fill": fill}
    P, tries = cut_candidates(m, nrm, cen, area), []
    for i, p in enumerate(P):
        ends = [q[0] for q in P if abs(q[0] @ p[0]) < 0.02]                     # 끝면의 법선도 축 후보 (기울어진 부싱)
        tries += [((p,), a) for a in named + ends if abs(a @ p[0]) < 0.02]
        for q in P[i + 1:]:
            if abs(p[0] @ q[0]) < 0.02:
                a = np.cross(p[0], q[0])
                if len(named) > 1 or abs(a @ named[0]) > 0.999:
                    tries.append(((p, q), a / np.linalg.norm(a)))
    best = None
    for planes, a in tries:
        r = _try_planes(tri, planes, a)
        if r is None or (now is not None and (r["hole"] <= now["hole"] or r["fill"] < now["fill"] + 0.05)):
            continue
        # 채움 비율이 높은 것 (온전한 부싱은 바깥 윤곽이 볼록함), 비슷하면 적게 펼치는 것
        if best is None or r["fill"] > best["fill"] + 0.01 * (1 + len(planes) - len(best["planes"])):
            best = dict(r, planes=planes, axis=a)
    return best


def unfold(m, planes, tol=0.01):
    """메시를 거울면마다 한 번씩 펼친다 (절점 번호는 원래 것을 두고 뒤에 이어 붙임, 절점 세트도 함께)"""
    order = MIRROR_ORDER[m.family]
    corners = 8 if m.family == "hex8" else 4
    for n, d, *_ in planes:
        s = m.xyz @ n - d
        on = np.abs(s) < tol
        if s.max() > tol or on[m.conn[:, :corners]].all(1).any():
            raise ValueError(f"자른 면이 평평하지 않아 거울로 펼칠 수 없습니다 (면을 {s.max():.3f} mm 넘어간 절점)")
        m.xyz[on] -= s[on][:, None] * n
        N, new = len(m.xyz), np.nonzero(~on)[0]
        twin = np.arange(N)
        twin[new] = N + np.arange(len(new))
        ids = np.concatenate([m.node_ids, m.node_ids.max() + 1 + np.arange(len(new))])
        back = {int(a): int(b) for a, b in zip(m.node_ids, ids[twin])}
        m.nsets = {k: sorted(set(v) | {back[i] for i in v if i in back}) for k, v in m.nsets.items()}
        m.xyz = np.vstack([m.xyz, _reflect(m.xyz[new], (n, d))])
        m.conn = np.vstack([m.conn, twin[m.conn][:, order]])
        m.elem_ids = np.concatenate([m.elem_ids, m.elem_ids.max() + 1 + np.arange(len(m.elem_ids))])
        m.node_ids = ids


def complete(m, axis="auto") -> dict:
    """잘라 그린 모델이면 온전한 모델로 바꾸고 설명을 돌려준다. 온전한 모델이면 그대로 두고 {}
    axis : 펼치면서 알게 된 부싱 축 ("X", "Y", "Z" 또는 기울어진 축의 방향 벡터)"""
    cut = find_cut(m, axis)
    if cut is None:
        return {}
    n0 = len(m.conn)
    unfold(m, cut["planes"])
    part, a = {1: "1/2", 2: "1/4"}[len(cut["planes"])], cut["axis"]
    k = int(np.argmax(np.abs(a)))
    info = {"part": part, "axis": "XYZ"[k] if abs(a[k]) > 0.99999 else [float(v) for v in a * np.sign(a[k])],
            "elems_before": n0, "elems_after": len(m.conn),
            "planes": [{"normal": [round(float(v), 6) for v in p[0]], "d": round(p[1], 4), "area_mm2": round(p[2], 1)}
                       for p in cut["planes"]]}
    m.note(f"{part} 모델 -> 거울로 펼쳐 온전한 모델로 (요소 {n0} -> {len(m.conn)}개)")
    return info
