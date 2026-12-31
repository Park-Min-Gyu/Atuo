# -*- coding: utf-8 -*-
"""
hex_tools.py : [v29] 자동 헥사 공통 도구 - 요소 품질(scaled Jacobian, 모양, 부피), 관통 구멍 수, INP 쓰기, 확인 그림
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

# C3D8 절점 순서 : 아래 1-2-3-4, 위 5-6-7-8. 꼭짓점마다 이어진 세 절점과, 요소의 변 12 개
CORNER_NB = [(1, 3, 4), (2, 0, 5), (3, 1, 6), (0, 2, 7), (7, 5, 0), (4, 6, 1), (5, 7, 2), (6, 4, 3)]
HEX_EDGES = [(0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7)]


# ---------------------------------------------------------------------------
# 요소 품질
# ---------------------------------------------------------------------------
def _gauss_dN():
    """C3D8 2x2x2 적분점에서 형상함수 미분 (적분점 8, 절점 8, 3)"""
    xi = np.array([(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
                   (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)], float)
    out = np.zeros((8, 8, 3))
    for g, p in enumerate(xi / np.sqrt(3.0)):
        for a, (sx, sy, sz) in enumerate(xi):
            out[g, a] = (sx * (1 + sy * p[1]) * (1 + sz * p[2]) / 8, sy * (1 + sx * p[0]) * (1 + sz * p[2]) / 8,
                         sz * (1 + sx * p[0]) * (1 + sy * p[1]) / 8)
    return out


_GDN = _gauss_dN()


def hex_sj_coords(P):
    """P (n,8,3) 꼭짓점 좌표 -> 요소별 최소 scaled Jacobian. 정육면체 1, 0 이하 = 뒤집힘.
    [v27.2] 8 꼭짓점에 더해 Abaqus 가 실제로 검사하는 8 적분점(2x2x2)의 Jacobian 도 본다
    (꼭짓점은 멀쩡해도 심하게 비틀린 요소는 안쪽 적분점에서 음수가 될 수 있음)."""
    out = np.full(len(P), np.inf)
    for k, (a, b, d) in enumerate(CORNER_NB):
        p = P[:, k]
        e1, e2, e3 = P[:, a] - p, P[:, b] - p, P[:, d] - p
        det = np.einsum("ij,ij->i", e1, np.cross(e2, e3))
        nrm = np.linalg.norm(e1, axis=1) * np.linalg.norm(e2, axis=1) * np.linalg.norm(e3, axis=1)
        out = np.minimum(out, det / np.maximum(nrm, 1e-300))
    J = np.einsum("gak,naj->ngkj", _GDN, P)               # (n, 8, 3, 3) : 행 = d/dxi_k
    r0, r1, r2 = J[:, :, 0, :], J[:, :, 1, :], J[:, :, 2, :]
    det = np.einsum("ngj,ngj->ng", r0, np.cross(r1, r2))
    nrm = np.linalg.norm(r0, axis=2) * np.linalg.norm(r1, axis=2) * np.linalg.norm(r2, axis=2)
    return np.minimum(out, (det / np.maximum(nrm, 1e-300)).min(axis=1))


def hex_sj(x, c):
    return hex_sj_coords(x[c])


def hex_shape_coords(P):
    """[v28] 모양 지표 (꼭짓점 Jacobian 의 역 조건수) : 정육면체 1, 납작한 판일수록 0 에 가까움 (가로세로 비 10 이면 약 0.2).
    scaled Jacobian 은 각도만 보고 두께는 안 봐서 얇은 판 요소(경계층)를 못 잡는다 -> 이 지표로 보완"""
    out = np.full(len(P), np.inf)
    for k, (a, b, d) in enumerate(CORNER_NB):
        p = P[:, k]
        e1, e2, e3 = P[:, a] - p, P[:, b] - p, P[:, d] - p
        c23, c31, c12 = np.cross(e2, e3), np.cross(e3, e1), np.cross(e1, e2)
        det = np.einsum("ij,ij->i", e1, c23)
        fa = np.sqrt((e1 * e1).sum(1) + (e2 * e2).sum(1) + (e3 * e3).sum(1))
        fb = np.sqrt((c23 * c23).sum(1) + (c31 * c31).sum(1) + (c12 * c12).sum(1))
        out = np.minimum(out, 3.0 * det / np.maximum(fa * fb, 1e-300))
    return out


def hex_volume(x, c):
    """hex8 부피 (5 개 사면체 합 - 계산용일 뿐 요소는 헥사)"""
    v = 0.0
    for t in ((0, 1, 3, 4), (1, 2, 3, 6), (1, 4, 5, 6), (3, 4, 6, 7), (1, 3, 4, 6)):
        a, b, cc, d = x[c[:, t[0]]], x[c[:, t[1]]], x[c[:, t[2]]], x[c[:, t[3]]]
        v = v + np.einsum("ij,ij->i", b - a, np.cross(cc - a, d - a)) / 6.0
    return v


def tunnels(faces):
    """겉면(삼각형이나 사각형 연결)의 관통 구멍 수 : 공 0, 도넛 1. 셋 이상이 한 변에 붙은 표면이면 None.
    오일러 식  점 - 변 + 면 = 2 x (덩어리 - 관통 구멍) - 뚫린 테두리"""
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import connected_components
    n = faces.shape[1]
    e, c = np.unique(np.sort(np.concatenate([faces[:, [k, (k + 1) % n]] for k in range(n)]), 1), axis=0, return_counts=True)
    if c.max() > 2:
        return None

    def pieces(e):
        v, i = np.unique(e, return_inverse=True)
        i = i.reshape(-1, 2)
        return connected_components(csr_matrix((np.ones(len(i)), (i[:, 0], i[:, 1])), shape=(len(v), len(v))))[0] if len(v) else 0

    return int(round(pieces(e) - 0.5 * (len(np.unique(e)) - len(e) + len(faces) + pieces(e[c == 1]))))


# ---------------------------------------------------------------------------
# 결과 쓰기
# ---------------------------------------------------------------------------
def write_inp(path, X, conn, etype="C3D8H", header=""):
    lines = [f"** {header}", "*NODE"]
    # [v27.4] 0 에 아주 가까운 값이 '-0.000000' 으로 나가지 않게 0 으로 (고정소수점이라 지수 표기는 원래 없음)
    Xw = np.where(np.abs(X) < 5e-7, 0.0, X)
    lines += [f"{i}, {x:.6f}, {y:.6f}, {z:.6f}" for i, (x, y, z) in enumerate(Xw, 1)]
    lines.append(f"*ELEMENT, TYPE={etype}, ELSET=RUBBER")
    lines += [f"{e}, " + ", ".join(str(int(v)) for v in c) for e, c in enumerate(conn + 1, 1)]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def slice_polys(X, conn, normal_axis, z0):
    """헥사 메시를 좌표면(normal_axis = z0)으로 자른 단면 다각형 목록 + 요소 번호"""
    d = X[:, normal_axis] - z0
    D = d[conn]
    E = np.nonzero((D.min(1) < 0) & (D.max(1) > 0))[0]
    ea = np.array([a for a, _ in HEX_EDGES])
    eb = np.array([b for _, b in HEX_EDGES])
    da, db = D[E][:, ea], D[E][:, eb]
    cut = (da * db) < 0
    t = da / np.where(cut, da - db, 1.0)
    Pa, Pb = X[conn[E][:, ea]], X[conn[E][:, eb]]
    P = Pa + (Pb - Pa) * t[..., None]
    o = [k for k in range(3) if k != normal_axis]
    polys, ids = [], []
    for i in range(len(E)):
        pts = P[i][cut[i]][:, o]
        if len(pts) < 3:
            continue
        c = pts.mean(0)
        polys.append(pts[np.argsort(np.arctan2(pts[:, 1] - c[1], pts[:, 0] - c[0]))])
        ids.append(E[i])
    return polys, np.array(ids, dtype=np.int64), o


def save_picture(png, X, conn, quads, sj, ax, title="", h=2.0):
    """메시 확인 그림 : 겉면(품질 색) / 축에 수직인 단면 / 축을 지나는 단면 / 품질 분포"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import PolyCollection
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    cmap = plt.get_cmap("RdYlGn")
    fig = plt.figure(figsize=(15, 11.5))
    a1 = fig.add_subplot(2, 2, 1, projection="3d")
    nmin = np.full(len(X), np.inf)
    np.minimum.at(nmin, conn.ravel(), np.repeat(sj, conn.shape[1]))
    qsj = nmin[quads].min(axis=1)
    a1.add_collection3d(Poly3DCollection(X[quads], facecolors=cmap(np.clip(qsj, 0, 1)),
                                         edgecolors=(0, 0, 0, 0.3), linewidths=0.15))
    lo, hi = X.min(0), X.max(0)
    c, r = 0.5 * (lo + hi), 0.5 * float((hi - lo).max())
    a1.set_xlim(c[0] - r, c[0] + r)
    a1.set_ylim(c[1] - r, c[1] + r)
    a1.set_zlim(c[2] - r, c[2] + r)
    a1.view_init(elev=28, azim=35)
    a1.set_axis_off()
    a1.set_title("surface (color = worst scaled Jacobian at the face)")
    radial = [k for k in range(3) if k != ax][0]
    for pos, nax, name in ((2, ax, f"cross-section normal to axis {'XYZ'[ax]} (mid)"),
                           (3, radial, f"section through the axis (normal {'XYZ'[radial]})")):
        aa = fig.add_subplot(2, 2, pos)
        z0 = 0.5 * (lo[nax] + hi[nax]) + 0.37 * h
        polys, ids, o = slice_polys(X, conn, nax, z0)
        if polys:
            aa.add_collection(PolyCollection(polys, facecolors=cmap(np.clip(sj[ids], 0, 1)), edgecolors="k",
                                             linewidths=0.3))
            aa.autoscale()
        aa.set_aspect("equal")
        aa.set_xlabel("XYZ"[o[0]])
        aa.set_ylabel("XYZ"[o[1]])
        aa.set_title(name)
    a4 = fig.add_subplot(2, 2, 4)
    a4.hist(sj, bins=50, range=(min(0.0, float(sj.min())), 1.0), color="#4477aa")
    a4.set_yscale("log")
    a4.set_xlabel("scaled Jacobian (1 = perfect cube, 0 = flat)")
    a4.set_ylabel("elements")
    a4.set_title(f"min {sj.min():.3f}   mean {sj.mean():.3f}   <0.2: {int((sj < 0.2).sum())}   n = {len(sj)}")
    fig.suptitle(title)
    fig.tight_layout()
    fig.savefig(png, dpi=100)
    plt.close(fig)
