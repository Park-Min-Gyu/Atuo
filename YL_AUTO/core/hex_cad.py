# -*- coding: utf-8 -*-
"""
hex_cad.py : [v29] 자동 헥사 1 단계 - CAD 읽기와 형상 파악

  - CAD 를 촘촘한 삼각형 표면으로 바꾸고 (cad_surface), 매끈하게 이어지는 면끼리 한 패치로 묶는다 (make_patches).
    30 도 이상 꺾이는 곳만 '모서리'로 남긴다.
  - 어떤 점에서 표면이나 모서리선까지 가장 가까운 점을 빠르게 찾는다 (SurfQuery, CurveQuery)
  - 층을 쌓을 축, 축에 수직인 끝면의 높이, 둥근 면이 있는 높이 구간을 찾는다
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from core.hex_tools import tunnels

GRID_EXT = {".stp", ".step", ".igs", ".iges", ".brep"}


# ---------------------------------------------------------------------------
# CAD -> 삼각형 표면, 패치, 모서리
# ---------------------------------------------------------------------------
def _read_shape(src: str):
    ext = Path(src).suffix.lower()
    if ext == ".brep":
        from OCP.BRep import BRep_Builder
        from OCP.BRepTools import BRepTools
        from OCP.TopoDS import TopoDS_Shape
        shape = TopoDS_Shape()
        (getattr(BRepTools, "Read_s", None) or BRepTools.Read)(shape, str(src), BRep_Builder())
        return shape
    if ext in (".igs", ".iges"):
        from OCP.IGESControl import IGESControl_Reader as Reader
    else:
        from OCP.STEPControl import STEPControl_Reader as Reader
    r = Reader()
    if int(r.ReadFile(str(src))) != 1:
        raise RuntimeError(f"CAD 파일을 읽지 못함: {src}")
    r.TransferRoots()
    return r.OneShape()


def _weld(V, F, tol=2e-4):
    """면마다 따로 만든 삼각형의 겹치는 꼭짓점을 하나로 합침"""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree
    n = len(V)
    pairs = cKDTree(V).query_pairs(tol, output_type="ndarray")
    if len(pairs):
        g = coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(n, n))
        _, lab = connected_components(g, directed=False)
    else:
        lab = np.arange(n)
    Vw = np.zeros((int(lab.max()) + 1, 3))
    Vw[lab] = V
    Fw = lab[F]
    keep = (Fw[:, 0] != Fw[:, 1]) & (Fw[:, 1] != Fw[:, 2]) & (Fw[:, 2] != Fw[:, 0])
    T = Vw[Fw]
    area = 0.5 * np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1)
    return Vw, Fw, keep & (area > 1e-12)


def _solids(shape):
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    solid_of = getattr(TopoDS, "Solid_s", None) or TopoDS.Solid
    out, e = [], TopExp_Explorer(shape, TopAbs_SOLID)
    while e.More():
        out.append(solid_of(e.Current()))
        e.Next()
    return out


def _volume(shape):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    g = GProp_GProps()
    (getattr(BRepGProp, "VolumeProperties_s", None) or BRepGProp.VolumeProperties)(shape, g)
    return abs(float(g.Mass()))


def cad_surface(src: str, deflection: float = 0.02, angular: float = 0.25, solid: str = "largest") -> dict:
    """solid = 'largest' : 솔리드가 여러 개면(예: 고무 본체 + 스너버) 가장 큰 것만 메시. 'all' : 전부"""
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS
    face_of = getattr(TopoDS, "Face_s", None) or TopoDS.Face
    tri_of = getattr(BRep_Tool, "Triangulation_s", None) or BRep_Tool.Triangulation
    shape = _read_shape(src)
    vol = None
    others = []
    try:
        sols = _solids(shape)
        if len(sols) > 1 and solid == "largest":
            vols = [_volume(x) for x in sols]
            k = int(np.argmax(vols))
            others = [round(v, 1) for i, v in enumerate(vols) if i != k]
            shape = sols[k]
        vol = _volume(shape)
    except Exception:
        pass
    BRepMesh_IncrementalMesh(shape, deflection, False, angular, True)
    Vs, Fs, Is = [], [], []
    off = n_face = n_skip = 0
    e = TopExp_Explorer(shape, TopAbs_FACE)
    while e.More():
        f = face_of(e.Current())
        loc = TopLoc_Location()
        tri = tri_of(f, loc)
        if tri is None or tri.NbTriangles() == 0:
            n_skip += 1
        else:
            trsf = loc.Transformation()
            V = np.array([[p.X(), p.Y(), p.Z()] for p in
                          (tri.Node(i).Transformed(trsf) for i in range(1, tri.NbNodes() + 1))])
            T = np.array([tri.Triangle(i).Get() for i in range(1, tri.NbTriangles() + 1)], dtype=np.int64) - 1
            if f.Orientation() == TopAbs_REVERSED:
                T = T[:, [0, 2, 1]]
            Vs.append(V)
            Fs.append(T + off)
            Is.append(np.full(len(T), n_face, dtype=np.int64))
            off += len(V)
        n_face += 1
        e.Next()
    if not Fs:
        raise RuntimeError("CAD 에서 삼각형을 하나도 만들지 못함")
    V, F, fid = np.vstack(Vs), np.vstack(Fs), np.concatenate(Is)
    V, F, keep = _weld(V, F)
    return {"V": V, "F": F[keep], "fid": fid[keep], "n_face": n_face, "n_skip": n_skip, "volume": vol,
            "other_solids": others}


def make_patches(V, F, fid, angle_deg=30.0, h=None, concave_smooth=False) -> dict:
    """매끈하게 이어지는 CAD 면을 패치로 묶고, 패치 사이의 날카로운 모서리(삼각형 변)를 돌려줌"""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    T = V[F]
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    a2 = np.linalg.norm(n, axis=1)
    nrm = n / np.maximum(a2, 1e-300)[:, None]
    m = len(F)
    E = np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), axis=1)
    Et = np.tile(np.arange(m), 3)
    o = np.lexsort((E[:, 1], E[:, 0]))
    E, Et = E[o], Et[o]
    new = np.ones(len(E), bool)
    new[1:] = np.any(E[1:] != E[:-1], axis=1)
    start = np.nonzero(new)[0]
    size = np.diff(np.append(start, len(E)))
    s2 = start[size == 2]
    t1, t2, ev = Et[s2], Et[s2 + 1], E[s2]
    f1, f2 = fid[t1], fid[t2]
    ang = np.degrees(np.arccos(np.clip(np.abs(np.einsum("ij,ij->i", nrm[t1], nrm[t2])), 0.0, 1.0)))
    if concave_smooth:
        # [v27.3] 오목한 모서리(안쪽으로 꺾인 곳)는 날카로운 모서리로 보지 않음 -> 경계층이 그 모서리를 둥글게 지나감
        cen = T.mean(axis=1)
        concave = np.einsum("ij,ij->i", cen[t2] - cen[t1], nrm[t1]) > 0
        ang = np.where(concave, 0.0, ang)
    nf = int(fid.max()) + 1
    d = f1 != f2
    key = np.minimum(f1, f2)[d] * nf + np.maximum(f1, f2)[d]
    aa = ang[d]
    merge = []
    if len(key):
        o = np.argsort(key, kind="stable")
        key, aa = key[o], aa[o]
        st = np.nonzero(np.r_[True, key[1:] != key[:-1]])[0]
        en = np.r_[st[1:], len(key)]
        for s, e in zip(st, en):
            if np.percentile(aa[s:e], 75) <= angle_deg:
                merge.append((key[s] // nf, key[s] % nf))
    if merge:
        mm = np.array(merge, dtype=np.int64)
        g = coo_matrix((np.ones(len(mm)), (mm[:, 0], mm[:, 1])), shape=(nf, nf))
        _, pof = connected_components(g, directed=False)
    else:
        pof = np.arange(nf)
    _, tp = np.unique(pof[fid], return_inverse=True)
    tp = tp.reshape(-1)
    n_smooth = int(tp.max()) + 1
    n_abs = 0
    if h:
        tp, n_abs = absorb_small_patches(V, F, tp, 0.5 * a2, t1, t2, ev, h)
        _, tp = np.unique(tp, return_inverse=True)
        tp = tp.reshape(-1)
    p1, p2 = tp[t1], tp[t2]
    fe = p1 != p2
    return {"tpatch": tp, "nrm": nrm, "area": 0.5 * a2, "feat_v": ev[fe],
            "feat_p": np.sort(np.stack([p1[fe], p2[fe]], 1), axis=1), "n_patch": int(tp.max()) + 1,
            "n_smooth_groups": n_smooth, "n_absorbed": n_abs}


def absorb_small_patches(V, F, tp, area, t1, t2, ev, h, a_min_ratio=1.5, w_min_ratio=0.5):
    """요소(h)보다 작은 패치(양각 글자, 좁은 모따기 띠 등)는 가장 길게 맞닿은 이웃 패치에 합침
    -> 그런 곳의 모서리선은 메시가 따라가지 않는다 (2 mm 요소로는 표현할 수 없는 크기)."""
    npch = int(tp.max()) + 1
    parea = np.bincount(tp, weights=area, minlength=npch)
    pa, pb = tp[t1], tp[t2]
    d = pa != pb
    pa, pb = pa[d], pb[d]
    el = np.linalg.norm(V[ev[d, 0]] - V[ev[d, 1]], axis=1)
    perim = np.bincount(pa, weights=el, minlength=npch) + np.bincount(pb, weights=el, minlength=npch)
    rep = np.arange(npch)
    width = 2.0 * parea / np.maximum(perim, 1e-12)
    small = (parea < a_min_ratio * h * h) | (width < w_min_ratio * h)
    n_abs = 0
    for s in np.argsort(parea):
        if not small[s] or rep[s] != s:
            continue
        la, lb = rep[pa], rep[pb]
        m1, m2 = (la == s) & (lb != s), (lb == s) & (la != s)
        if not (m1.any() or m2.any()):
            continue
        nbr = np.concatenate([lb[m1], la[m2]])
        ln = np.concatenate([el[m1], el[m2]])
        tot = np.bincount(nbr, weights=ln, minlength=npch)
        q = int(np.argmax(tot))
        rep[rep == s] = q
        parea[q] += parea[s]
        n_abs += 1
    return rep[tp], n_abs


def refine(V, F, max_edge):
    """거리 계산용 : 긴 삼각형을 가장 긴 변의 중점에서 2 분할 (max_edge 이하까지, 원래 삼각형 번호 유지)"""
    P = V[F]
    owner = np.arange(len(F))
    outP, outO = [], []
    for _ in range(60):
        L = np.stack([np.linalg.norm(P[:, 1] - P[:, 0], axis=1), np.linalg.norm(P[:, 2] - P[:, 1], axis=1),
                      np.linalg.norm(P[:, 0] - P[:, 2], axis=1)], 1)
        big = L.max(1) > max_edge
        outP.append(P[~big])
        outO.append(owner[~big])
        if not big.any():
            break
        Q, o, k = P[big], owner[big], np.argmax(L[big], axis=1)
        idx = np.stack([k, (k + 1) % 3, (k + 2) % 3], 1)
        R = Q[np.arange(len(Q))[:, None], idx]
        m = 0.5 * (R[:, 0] + R[:, 1])
        P = np.concatenate([np.stack([R[:, 0], m, R[:, 2]], 1), np.stack([m, R[:, 1], R[:, 2]], 1)])
        owner = np.concatenate([o, o])
    else:
        outP.append(P)
        outO.append(owner)
    return np.concatenate(outP), np.concatenate(outO)


# ---------------------------------------------------------------------------
# 표면 / 모서리선 / 꼭짓점 위 가장 가까운 점
# ---------------------------------------------------------------------------
def _dot(a, b):
    return np.einsum("ij,ij->i", a, b)


def closest_on_tri(p, a, b, c):
    """점 p 에서 삼각형 abc 위 가장 가까운 점 (Ericson, 벡터화)"""
    ab, ac = b - a, c - a
    ap, bp, cp = p - a, p - b, p - c
    d1, d2 = _dot(ab, ap), _dot(ac, ap)
    d3, d4 = _dot(ab, bp), _dot(ac, bp)
    d5, d6 = _dot(ab, cp), _dot(ac, cp)
    va, vb, vc = d3 * d6 - d5 * d4, d5 * d2 - d1 * d6, d1 * d4 - d3 * d2
    eps = 1e-300
    den = va + vb + vc
    den = np.where(np.abs(den) < eps, eps, den)
    res = a + ab * (vb / den)[:, None] + ac * (vc / den)[:, None]
    m = (va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0)
    t = (d4 - d3) / np.maximum((d4 - d3) + (d5 - d6), eps)
    res = np.where(m[:, None], b + (c - b) * t[:, None], res)
    m = (vb <= 0) & (d2 >= 0) & (d6 <= 0)
    t = d2 / np.maximum(d2 - d6, eps)
    res = np.where(m[:, None], a + ac * t[:, None], res)
    m = (d6 >= 0) & (d5 <= d6)
    res = np.where(m[:, None], c, res)
    m = (vc <= 0) & (d1 >= 0) & (d3 <= 0)
    t = d1 / np.maximum(d1 - d3, eps)
    res = np.where(m[:, None], a + ab * t[:, None], res)
    m = (d3 >= 0) & (d4 <= d3)
    res = np.where(m[:, None], b, res)
    m = (d1 <= 0) & (d2 <= 0)
    res = np.where(m[:, None], a, res)
    return res


class SurfQuery:
    """잘게 나눈 삼각형 표면에서 가장 가까운 점 (패치 제한, 법선 방향 조건 가능)"""

    def __init__(self, P, patch, nrm):
        from scipy.spatial import cKDTree
        self.P, self.patch, self.nrm = P, patch, nrm
        self.tree = cKDTree(P.mean(axis=1))
        self._pt = {}

    def _patch_tree(self, p):
        if p not in self._pt:
            from scipy.spatial import cKDTree
            idx = np.nonzero(self.patch == p)[0]
            self._pt[p] = (cKDTree(self.P[idx].mean(axis=1)), idx) if len(idx) else (None, idx)
        return self._pt[p]

    def closest(self, X, k=12, patch=None, ndir=None, ncos=0.0):
        X = np.asarray(X, float)
        n = len(X)
        Y, D, TI = X.copy(), np.full(n, np.inf), np.full(n, -1, dtype=np.int64)
        if n == 0:
            return Y, D, TI
        groups = [(-1, np.arange(n))] if patch is None else [(int(p), np.nonzero(patch == p)[0]) for p in np.unique(patch)]
        for p, idx in groups:
            if p < 0:
                tree, sub = self.tree, None
            else:
                tree, sub = self._patch_tree(p)
                if tree is None:
                    tree, sub = self.tree, None
            kk = int(min(k, tree.n))
            _, cand = tree.query(X[idx], k=kk)
            cand = np.asarray(cand).reshape(len(idx), kk)
            if sub is not None:
                cand = sub[cand]
            c = cand.ravel()
            Xi = np.repeat(X[idx], kk, axis=0)
            Yc = closest_on_tri(Xi, self.P[c, 0], self.P[c, 1], self.P[c, 2])
            d = np.linalg.norm(Yc - Xi, axis=1)
            de = d
            if ndir is not None:
                cs = _dot(self.nrm[c], np.repeat(ndir[idx], kk, axis=0))
                de = d + np.where(cs < ncos, 1e6, 0.0)
            j = np.argmin(de.reshape(len(idx), kk), axis=1)
            s = np.arange(len(idx)) * kk + j
            Y[idx], D[idx], TI[idx] = Yc[s], d[s], c[s]
        return Y, D, TI


class CurveQuery:
    """날카로운 모서리선(패치 쌍별) 위 가장 가까운 점"""

    def __init__(self, V, feat_v, feat_p, max_seg):
        from scipy.spatial import cKDTree
        self.trees = {}
        self.nP = int(feat_p.max()) + 1 if len(feat_p) else 1
        if not len(feat_v):
            self.A = self.B = np.zeros((0, 3))
            return
        A, B = V[feat_v[:, 0]], V[feat_v[:, 1]]
        L = np.linalg.norm(B - A, axis=1)
        ns = np.maximum(1, np.ceil(L / max_seg).astype(np.int64))
        rep = np.repeat(np.arange(len(A)), ns)
        k = np.arange(len(rep)) - np.repeat(np.cumsum(ns) - ns, ns)
        t0, t1 = k / ns[rep], (k + 1) / ns[rep]
        self.A = A[rep] + (B[rep] - A[rep]) * t0[:, None]
        self.B = A[rep] + (B[rep] - A[rep]) * t1[:, None]
        key = feat_p[rep, 0] * self.nP + feat_p[rep, 1]
        mid = 0.5 * (self.A + self.B)
        for kk in np.unique(key):
            idx = np.nonzero(key == kk)[0]
            self.trees[int(kk)] = (cKDTree(mid[idx]), idx)

    def key(self, pa, pb):
        return np.minimum(pa, pb) * self.nP + np.maximum(pa, pb)

    def has(self, keys):
        return np.array([int(k) in self.trees for k in np.atleast_1d(keys)], dtype=bool)

    def closest(self, X, keys):
        X = np.asarray(X, float)
        Y, D = X.copy(), np.full(len(X), np.inf)
        for kk in np.unique(keys):
            sel = np.nonzero(keys == kk)[0]
            if int(kk) not in self.trees:
                continue
            tree, idx = self.trees[int(kk)]
            k = int(min(6, len(idx)))
            _, c = tree.query(X[sel], k=k)
            c = idx[np.asarray(c).reshape(len(sel), k)].ravel()
            P = np.repeat(X[sel], k, axis=0)
            a, ab = self.A[c], self.B[c] - self.A[c]
            t = np.clip(_dot(P - a, ab) / np.maximum(_dot(ab, ab), 1e-300), 0.0, 1.0)
            q = a + ab * t[:, None]
            d = np.linalg.norm(q - P, axis=1).reshape(len(sel), k)
            j = np.argmin(d, axis=1)
            Y[sel] = q.reshape(len(sel), k, 3)[np.arange(len(sel)), j]
            D[sel] = d[np.arange(len(sel)), j]
        return Y, D


def find_corners(V, feat_v, feat_p):
    """날카로운 모서리선이 3 패치 이상 만나거나 갈라지는/끝나는 꼭짓점"""
    if not len(feat_v):
        return np.zeros((0, 3)), []
    vv = feat_v.ravel()
    deg = np.bincount(vv, minlength=len(V))
    vp = np.unique(np.stack([np.repeat(vv, 2), np.repeat(feat_p, 2, axis=0).ravel()], 1), axis=0)
    npatch = np.bincount(vp[:, 0], minlength=len(V))
    cand = np.nonzero((npatch >= 3) | (deg >= 3) | (deg == 1))[0]
    sets = []
    for v in cand:
        sets.append(set(vp[vp[:, 0] == v, 1].tolist()))
    return V[cand], sets


# ---------------------------------------------------------------------------
# 축, 끝면, 둥근 면 구간
# ---------------------------------------------------------------------------
def find_axis(tri, lo, hi, nrm, area):
    """층을 쌓을 축과 중심 (축 번호, 중심, 보어 그림자 넓이). tri : 잘게 나눈 표면 삼각형 (n, 3, 3).
    관통 구멍(보어)이 보이는 방향이 축. 구멍이 없는 형상(부분 모델 등)은 옆면과 끝면이 가장 많은 방향"""
    from core import shape_general
    cell = max(float(np.linalg.norm(hi - lo)) / 400.0, 1e-6)
    center, best = 0.5 * (lo + hi), (0.0, None, None)
    for ax in range(3):
        o = [k for k in range(3) if k != ax]
        b = shape_general.pick_bore(shape_general.footprint(tri[:, :, o], cell))
        if b is not None and b["area"] > best[0]:
            best = (float(b["area"]), ax, b["centroid"])
    if best[1] is not None:
        center[[k for k in range(3) if k != best[1]]] = best[2]
        return best[1], center, best[0]
    c = np.abs(nrm)
    fit = [(area[(c[:, k] < 0.08) | (c[:, k] > 0.92)].sum() / area.sum()) for k in range(3)]
    return int(np.argmax(np.round(fit, 2) - 1e-4 * (hi - lo) / (hi - lo).max())), center, 0.0


def axial_planes(V, F, nrm, area, ax, h):
    """축에 수직인 평면(끝면, 단차면)의 위치와 넓이 -> 격자면을 맞출 후보"""
    m = np.abs(nrm[:, ax]) > 0.9998
    if not m.any():
        return []
    c = V[F[m]][:, :, ax].mean(axis=1)
    a = area[m]
    _, inv = np.unique(np.round(c / 0.02).astype(np.int64), return_inverse=True)
    inv = inv.reshape(-1)
    A = np.bincount(inv, weights=a)
    C = np.bincount(inv, weights=a * c) / np.maximum(A, 1e-300)
    good = A >= max(2.0 * h * h, 0.01 * A.sum())
    return sorted(zip(C[good].tolist(), A[good].tolist()), key=lambda t: -t[1])


def curved_axial_ranges(V, F, ax, h, lo_cos=0.08, hi_cos=0.92):
    """[v28.5] 둥근 면/기운 면(필렛, 모따기)이 있는 축 방향 구간 [(y0, y1), ...].
    면 법선이 축과 비스듬한 삼각형(|cos| 0.08~0.92 : 탈형 구배 4.6 도 이하와 끝면은 제외)의 축 방향 범위를 합친다.
    아주 작은 조각(양각 글자, 작은 돌기)만 있는 구간은 뺀다."""
    T = V[F]
    nv = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    a2 = np.linalg.norm(nv, axis=1)
    c = np.abs(nv[:, ax]) / np.maximum(a2, 1e-30)
    m = (c > lo_cos) & (c < hi_cos) & (a2 > 0)
    if not m.any():
        return []
    y0, y1, ar = T[m][:, :, ax].min(1), T[m][:, :, ax].max(1), 0.5 * a2[m]
    ivs = []
    for i in np.argsort(y0):
        if ivs and y0[i] <= ivs[-1][1] + 0.5 * h:
            ivs[-1][1] = max(ivs[-1][1], y1[i])
            ivs[-1][2] += ar[i]
        else:
            ivs.append([y0[i], y1[i], ar[i]])
    out = []
    for a, b, area in ivs:
        if area < 0.5 * h * h:
            continue
        a, b = a - 0.25 * h, b + 0.25 * h
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((float(a), float(b)))
    return out


# ---------------------------------------------------------------------------
# 형상 안/밖 : 축 방향 광선이 표면을 몇 번 지났는지 (홀수 번 지났으면 안쪽)
# ---------------------------------------------------------------------------
def _ray_hits(V, F, ax, R, cell):
    """2D 위치 R 에서 쏜 축 방향 광선이 표면을 지나는 (광선 번호, 높이). 광선과 삼각형은 cell 크기 바구니로 짝지음"""
    o = [k for k in range(3) if k != ax]
    T = V[F]
    ta, tb, td = T[:, :, o[0]], T[:, :, o[1]], T[:, :, ax]
    lo = np.minimum(R.min(0), [ta.min(), tb.min()]) - cell
    nb = (np.floor((np.maximum(R.max(0), [ta.max(), tb.max()]) - lo) / cell) + 2).astype(np.int64)
    rb = np.floor((R - lo) / cell).astype(np.int64)
    rk = rb[:, 0] * nb[1] + rb[:, 1]
    order = np.argsort(rk, kind="stable")
    rk = rk[order]
    i0, i1 = (np.floor((f(ta, 1) - lo[0]) / cell).astype(np.int64) for f in (np.min, np.max))
    j0, j1 = (np.floor((f(tb, 1) - lo[1]) / cell).astype(np.int64) for f in (np.min, np.max))
    nj = j1 - j0 + 1
    cnt = (i1 - i0 + 1) * nj
    tri = np.repeat(np.arange(len(F)), cnt)
    off = np.arange(len(tri)) - np.repeat(np.cumsum(cnt) - cnt, cnt)
    key = (i0[tri] + off // nj[tri]) * nb[1] + j0[tri] + off % nj[tri]
    a, b = np.searchsorted(rk, key, "left"), np.searchsorted(rk, key, "right")
    m = b > a
    tri, a, c = tri[m], a[m], (b - a)[m]
    rays, zs, cs, s = [np.zeros(0, np.int64)], [np.zeros(0)], np.cumsum(c), 0
    while s < len(tri):                            # 메모리를 아끼려고 300 만 쌍씩
        e = max(int(np.searchsorted(cs, (cs[s - 1] if s else 0) + 3_000_000, "right")), s + 1)
        cc = c[s:e]
        t = np.repeat(tri[s:e], cc)
        k = np.arange(len(t)) - np.repeat(np.cumsum(cc) - cc, cc)
        ray = order[np.repeat(a[s:e], cc) + k]
        x, y = ta[t] - R[ray, 0:1], tb[t] - R[ray, 1:2]
        w = np.stack([x[:, 1] * y[:, 2] - x[:, 2] * y[:, 1], x[:, 2] * y[:, 0] - x[:, 0] * y[:, 2],
                      x[:, 0] * y[:, 1] - x[:, 1] * y[:, 0]], 1)
        hit = (w > 0).all(1) | (w < 0).all(1)
        rays.append(ray[hit])
        zs.append((w[hit] * td[t[hit]]).sum(1) / w[hit].sum(1))
        s = e
    return np.concatenate(rays), np.concatenate(zs)


def inside(V, F, ax, P2, zs, cell=1.0):
    """2D 위치 P2 (n,2) x 높이 zs (k,) 가 형상 안인지 (n,k), 그리고 믿을 수 있는 광선인지 (n,).
    닫힌 표면이면 광선은 짝수 번 지난다. 홀수 번이면 CAD 틈을 지난 것이므로 그 광선은 쓰지 않는다"""
    zs = np.asarray(zs, float)
    ray, z = _ray_hits(V, F, ax, P2 + np.array([1.234567e-5, 2.345678e-5]), cell)   # 모서리에 정확히 걸리지 않게 살짝 비킴
    n = len(P2)
    cnt = np.bincount(ray, minlength=n)
    lo = min(zs.min(), z.min() if len(z) else zs.min()) - 1.0
    sc = 0.999 / (max(zs.max(), z.max() if len(z) else zs.max()) + 1.0 - lo)
    key = np.sort(ray + (z - lo) * sc)
    before = np.searchsorted(key, (np.arange(n)[:, None] + (zs - lo) * sc).ravel(), "left").reshape(n, len(zs))
    odd = (before - np.r_[0, np.cumsum(cnt)][:-1, None]) % 2 == 1
    ok = cnt % 2 == 0
    return odd & ok[:, None], ok


# ---------------------------------------------------------------------------
# 형상 묶음
# ---------------------------------------------------------------------------
class Surface:
    """패치로 나눈 CAD 표면 : 가장 가까운 점 찾기(SQ 면, CQ 모서리선)와 꼭짓점"""

    def __init__(self, V, F, fine, P, h):
        tri, own = fine
        self.P = P
        self.SQ = SurfQuery(tri, P["tpatch"][own], P["nrm"][own])
        self.CQ = CurveQuery(V, P["feat_v"], P["feat_p"], 0.25 * h)
        self.corners = find_corners(V, P["feat_v"], P["feat_p"])


class Geometry:
    """CAD 파일 하나에서 뽑은 것 전부 (다음 단계들은 이것만 본다)"""

    def __init__(self, src, h, opts, log=print):
        S = cad_surface(str(src), opts["deflection"], opts["angular"])
        self.V, self.F, self.volume, self.h = S["V"], S["F"], S["volume"], h
        self.n_skip, self.others = S["n_skip"], S["other_solids"]
        log(f"CAD: 면 {S['n_face']}개 (삼각형화 실패 {S['n_skip']}개), 삼각형 {len(self.F)}개, CAD 부피 {S['volume']}")
        if self.others:
            log(f"솔리드가 {1 + len(self.others)}개 -> 가장 큰 고무 본체만 메시. 따로 떨어진 솔리드(스너버 등) 부피 "
                f"{self.others} mm3 는 이 메시에 넣지 않음")
        V, F = self.V, self.F
        self.lo, self.hi, self.holes = V[F.ravel()].min(0), V[F.ravel()].max(0), tunnels(F)
        # 패치 두 벌 : [0] 모든 모서리를 날카롭게, [1] 오목한(안으로 꺾인) 모서리는 이어진 면으로
        angle = float(opts["feature_angle"])
        self.patches = [make_patches(V, F, S["fid"], angle, h, c) for c in (False, True)]
        P = self.patches[0]
        self.has_concave = len(P["feat_v"]) != len(self.patches[1]["feat_v"])
        self._fine, self._surf = refine(V, F, 0.5 * h), {}
        self.axis, self.center, self.bore = find_axis(self._fine[0], self.lo, self.hi, P["nrm"], P["area"])
        self.planes = axial_planes(V, F, P["nrm"], P["area"], self.axis, h)
        log(f"패치 {P['n_patch']}개 (날카로운 모서리 변 {len(P['feat_v'])}개), 축={'XYZ'[self.axis]} 보어 그림자 "
            f"{self.bore:.0f} mm2, 중심=({self.center[0]:.3f}, {self.center[1]:.3f}, {self.center[2]:.3f}), "
            f"축에 수직인 평면 {len(self.planes)}개, 관통 구멍 {self.holes}개")

    def surface(self, soft_concave):
        """soft_concave=True : 오목한 모서리를 둥글게 지나가는 표면"""
        if soft_concave not in self._surf:
            self._surf[soft_concave] = Surface(self.V, self.F, self._fine, self.patches[int(soft_concave)], self.h)
        return self._surf[soft_concave]

    def missing(self, X, quads, limit, n=40000):
        """메시가 CAD 를 빠뜨린 곳 찾기 : CAD 표면에 고르게 뿌린 n 점에서 메시 겉면까지 거리.
        반환 (limit(mm) 보다 먼 CAD 넓이 mm2, 가장 먼 거리, 그 위치)"""
        T = self._fine[0]
        a = np.cumsum(0.5 * np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1))
        P = T[np.searchsorted(a, (np.arange(n) + 0.5) / n * a[-1])].mean(1)
        M = X[np.vstack([quads[:, [0, 1, 2]], quads[:, [0, 2, 3]]])]
        d = SurfQuery(M, None, None).closest(P, k=12)[1]
        return float((d > limit).mean() * a[-1]), float(d.max()), P[int(np.argmax(d))]

    def inside_at(self, P2, z):
        """2D 위치들이 높이 z 에서 형상 안인지. z 가 배열이면 (위치, 높이) 표"""
        ok = inside(self.V, self.F, self.axis, P2, np.atleast_1d(z))[0]
        return ok if np.ndim(z) else ok[:, 0]
