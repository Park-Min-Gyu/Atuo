# -*- coding: utf-8 -*-
"""
hex_stack.py : [v29] 자동 헥사 3 단계 - 단면을 축 방향으로 쌓고, 겉면에 경계층을 한 겹 넣어 CAD 에 붙이기

  1) 층 높이  : 끝면과 단차면은 반드시 층 경계로. 둥근 면이 있는 구간은 얇은 층 (axis_nodes)
  2) 칸 고르기: 단면 사각형 x 층 = 칸. 형상 안에 절반 넘게 든 칸만 남긴다 (column_fractions, choose_cells)
                CAD 가 대칭이면 칸도 정확히 대칭으로 고른다
  3) 경계층   : 계단 모양 겉면에 패치마다 요소를 한 겹 씌우고, 그 겉면을 CAD 면/모서리선/꼭짓점으로 옮긴다 (wrap)
이 단계가 끝나면 모양은 CAD 와 맞지만 찌그러지거나 뒤집힌 요소가 남아 있다 -> hex_relax.py 에서 한꺼번에 편다.
"""
from __future__ import annotations

import copy

import numpy as np

from core.hex_cad import inside, _dot
from core.hex_tools import HEX_EDGES, hex_volume


# ---------------------------------------------------------------------------
# 1), 2) 층 높이와 칸 고르기
# ---------------------------------------------------------------------------
def axis_nodes(lo, hi, planes, h, fine=None, h_fine=None):
    """축 방향 절점 위치. 축에 수직인 평면(끝면, 단차면)은 그대로 절점으로.
    [v28.5] fine=[(y0, y1), ...], h_fine : 그 구간은 h_fine 간격, 밖으로 1.5 h 에 걸쳐 h 까지 서서히 키움"""
    use_fine = bool(fine) and h_fine is not None and 0 < float(h_fine) < h
    gap = min(0.45 * h, 0.6 * float(h_fine)) if use_fine else 0.45 * h      # 이보다 가까운 평면 둘은 하나로
    keep = []
    for c, _ in planes:
        if lo - 1e-6 <= c <= hi + 1e-6 and all(abs(c - k) >= gap for k in keep):
            keep.append(c)
    for c in (lo, hi):
        if all(abs(c - k) >= gap for k in keep):
            keep.append(c)
    keep.sort()
    nodes = [keep[0]]
    if not use_fine:
        for a, b in zip(keep[:-1], keep[1:]):
            n = max(1, int(round((b - a) / h)))
            nodes += list(a + (b - a) * np.arange(1, n + 1) / n)
        return np.array([nodes[0] - h] + nodes + [nodes[-1] + h])
    hf = float(h_fine)

    def spacing(y):
        d = np.full(np.shape(y), np.inf)
        for a, b in fine:
            d = np.minimum(d, np.maximum(0.0, np.maximum(a - y, y - b)))
        return hf + (h - hf) * np.clip(d / (1.5 * h), 0.0, 1.0)

    for a, b in zip(keep[:-1], keep[1:]):
        t = np.linspace(a, b, 401)
        w = 1.0 / spacing(t)
        W = np.concatenate([[0.0], np.cumsum(0.5 * (w[1:] + w[:-1]) * np.diff(t))])
        n = max(1, int(round(W[-1])))
        nodes += list(np.interp(W[-1] * np.arange(1, n + 1) / n, W, t))
    return np.array([nodes[0] - h] + nodes + [nodes[-1] + h])


def column_fractions(geo, X2, Q2, levels, n=5):
    """칸(사각형 q, 층 k)마다  frac : 형상 안에 든 비율,
    wall : 얇은 벽이 칸을 가로지르는지 (q, k, 3). 방향 0 = 변 0-1 과 나란한 벽, 1 = 변 1-2 와 나란한 벽, 2 = 축에 수직인 판.
    표본은 사각형 안 n x n 점 x 층 안 4 높이. 세 번째 값은 CAD 틈 때문에 못 쓴 광선 수"""
    s = (np.arange(n) + 0.5) / n
    u, v = (g.ravel() for g in np.meshgrid(s, s, indexing="ij"))
    w = np.stack([(1 - u) * (1 - v), u * (1 - v), u * v, (1 - u) * v], 1)
    P = np.einsum("sk,mkd->msd", w, X2[Q2]).reshape(-1, 2)
    z = (levels[:-1, None] + np.diff(levels)[:, None] * np.array([0.125, 0.375, 0.625, 0.875])).ravel()
    ins, ok = inside(geo.V, geo.F, geo.axis, P, z)
    m, nz = len(Q2), len(levels) - 1
    n_in, n_ok = ins.reshape(m, n * n, nz, 4).sum(3), ok.reshape(m, n * n).sum(1)
    solid = (n_in >= 2).reshape(m, n, n, nz)                   # 층 높이의 절반쯤 재료가 있는 점
    wall = np.stack([solid.any(2).all(1), solid.any(1).all(1), (n_in > 0).all(1)], 2)
    return n_in.sum(1) / np.maximum(4 * n_ok, 1)[:, None], wall, int((~ok).sum())


def _fans(X2, Q2):
    """2D 꼭짓점마다 둘러싼 사각형 (각도 순서) 과 이웃끼리 변을 공유하는지"""
    n = len(X2)
    vq = np.repeat(np.arange(len(Q2)), 4)
    vv = Q2.ravel()
    o = np.argsort(vv, kind="stable")
    vq, vv = vq[o], vv[o]
    ptr = np.concatenate([[0], np.cumsum(np.bincount(vv, minlength=n))])
    cen = X2[Q2].mean(axis=1)
    edges = set()
    for k in range(4):
        a, b = Q2[:, k], Q2[:, (k + 1) % 4]
        for x, y in zip(np.minimum(a, b).tolist(), np.maximum(a, b).tolist()):
            edges.add((x, y))
    fans = []
    for v in range(n):
        qs = vq[ptr[v]:ptr[v + 1]]
        if not len(qs):
            fans.append((qs, np.zeros(0, bool)))
            continue
        ang = np.arctan2(cen[qs, 1] - X2[v, 1], cen[qs, 0] - X2[v, 0])
        qs = qs[np.argsort(ang)]
        link = np.zeros(len(qs), bool)          # link[i] : qs[i] 와 qs[i+1] 이 v 를 지나는 변을 공유
        for i in range(len(qs)):
            qa, qb = Q2[qs[i]], Q2[qs[(i + 1) % len(qs)]]
            common = (set(qa.tolist()) & set(qb.tolist())) - {v}
            link[i] = any((min(v, c), max(v, c)) in edges for c in common) and len(qs) > 1
        fans.append((qs, link))
    return fans


def _crit_local(qs, link, s_lo, s_hi, has_lo, has_hi):
    """꼭짓점 (v, 축높이) 주위 칸 : 아래층/위층 x 부채꼴. 선택/비선택이 각각 면으로 이어져 있는지"""
    n = len(qs)
    nodes = []
    for layer, has, sv in ((0, has_lo, s_lo), (1, has_hi, s_hi)):
        if has:
            for i in range(n):
                nodes.append((layer, i, bool(sv[i])))
    open_fan = not link.all() or n == 1
    out_virtual = open_fan or not (has_lo and has_hi)
    idx = {(l, i): t for t, (l, i, _) in enumerate(nodes)}
    N = len(nodes) + (1 if out_virtual else 0)
    sel = [nd[2] for nd in nodes] + ([False] if out_virtual else [])
    adj = [[] for _ in range(N)]

    def add(a, b):
        adj[a].append(b)
        adj[b].append(a)
    for (l, i), t in idx.items():
        if l == 0 and (1, i) in idx:
            add(t, idx[(1, i)])
        if link[i] and (l, (i + 1) % n) in idx and n > 1:
            add(t, idx[(l, (i + 1) % n)])
    if out_virtual:
        vt = N - 1
        for (l, i), t in idx.items():
            if not (has_lo and has_hi):
                add(t, vt)
            elif (not link[i]) or (not link[(i - 1) % n]):
                add(t, vt)
    for want in (True, False):
        group = [t for t in range(N) if sel[t] == want]
        if len(group) <= 1:
            continue
        seen, stack = {group[0]}, [group[0]]
        while stack:
            u = stack.pop()
            for w in adj[u]:
                if sel[w] == want and w not in seen:
                    seen.add(w)
                    stack.append(w)
        if len(seen) < len(group):
            return True
    return False


BRIDGE_MIN = 0.25     # [v27.7] 떨어져 나간 조각을 본체에 다시 붙일 때 쓰는 칸의 최소 안쪽 비율


def clean_columns(sel, frac, X2, Q2, max_iter=60):
    """고른 칸 정리 : 가장 큰 덩어리만, 비다양체 꼭짓점은 칸을 더해서.
    [v27.7] 얇은 막(예: 코어 둘레의 얇은 고무층)을 가로지르는 칸이 절반 미만 안쪽이면 막이 끊겨 조각이 되고,
            예전에는 그 조각을 '가장 큰 덩어리가 아님' 으로 통째로 지웠다 (LHS bushing : 코어 한쪽 고무층 104 칸이 사라짐).
            지우기 전에, 조각과 본체에 동시에 닿아 있고 안쪽 비율이 BRIDGE_MIN 이상인 칸을 넣어 다시 잇는다."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    m, nz = sel.shape
    sel = sel.copy()
    nbr = _quad_neighbors_2d(Q2)
    fans = _fans(X2, Q2)
    added = dropped = 0
    # 3D 면 이웃 (같은 층 사각형 이웃 + 위아래)
    pa = np.repeat(np.arange(m)[:, None], 4, 1)[nbr >= 0]
    pb = nbr[nbr >= 0]
    lay = np.arange(nz)
    E1 = np.stack([(pa[:, None] * nz + lay).ravel(), (pb[:, None] * nz + lay).ravel()], 1)
    E2 = np.stack([(np.arange(m)[:, None] * nz + lay[:-1]).ravel(), (np.arange(m)[:, None] * nz + lay[1:]).ravel()], 1)
    E = np.vstack([E1, E2])
    fr = frac.ravel()

    def components(flat):
        ok = flat[E[:, 0]] & flat[E[:, 1]]
        g = coo_matrix((np.ones(int(ok.sum())), (E[ok, 0], E[ok, 1])), shape=(m * nz, m * nz))
        _, lab = connected_components(g, directed=False)
        lab = np.where(flat, lab, -1)
        keep = int(np.argmax(np.bincount(lab[flat]))) if flat.any() else -1
        return lab, keep

    bridged = 0
    for _ in range(6):
        flat = sel.ravel().copy()
        if flat.any():
            lab, keep = components(flat)
            for _b in range(6):          # 조각 -> 본체 다리 놓기 (조각끼리 이어진 경우를 위해 몇 번 반복)
                minor = flat & (lab != keep)
                if not minor.any():
                    break
                main = lab == keep
                a, b = E[:, 0], E[:, 1]
                near_minor = np.concatenate([b[minor[a] & ~flat[b]], a[minor[b] & ~flat[a]]])
                near_main = np.concatenate([b[main[a] & ~flat[b]], a[main[b] & ~flat[a]]])
                bridge = np.intersect1d(near_minor, near_main)
                bridge = bridge[fr[bridge] >= BRIDGE_MIN]
                if not len(bridge):
                    break
                flat[bridge] = True
                bridged += int(len(bridge))
                lab, keep = components(flat)
            drop = flat & (lab != keep)
            dropped += int(drop.sum())
            flat = flat & ~drop
            sel = flat.reshape(m, nz)
        changed = False
        for _it in range(max_iter):
            crit_cells = []
            for v, (qs, link) in enumerate(fans):
                if not len(qs):
                    continue
                S = sel[qs]                          # (n, nz)
                anyc = S.any(0)
                allc = S.all(0)
                for kk in range(nz + 1):
                    lo_ok, hi_ok = kk - 1 >= 0, kk <= nz - 1
                    s_lo = S[:, kk - 1] if lo_ok else None
                    s_hi = S[:, kk] if hi_ok else None
                    a_any = (lo_ok and anyc[kk - 1]) or (hi_ok and anyc[kk])
                    if not a_any:
                        continue
                    a_all = (lo_ok and allc[kk - 1] or not lo_ok) and (hi_ok and allc[kk] or not hi_ok)
                    if a_all and link.all() and lo_ok and hi_ok:
                        continue
                    if _crit_local(qs, link, s_lo, s_hi, lo_ok, hi_ok):
                        best, bc = -1.0, None
                        for layer, has in ((kk - 1, lo_ok), (kk, hi_ok)):
                            if not has:
                                continue
                            for q in qs:
                                if not sel[q, layer] and frac[q, layer] > best:
                                    best, bc = frac[q, layer], (q, layer)
                        if bc is not None:
                            crit_cells.append(bc)
            if not crit_cells:
                break
            for q, k in set(crit_cells):
                if not sel[q, k]:
                    sel[q, k] = True
                    added += 1
            changed = True
        if not changed:
            break
    return sel, added + bridged, dropped


def mirror_images(X2, Q2, center, levels):
    """칸 배열 (사각형, 층) 을 거울에 비춘 배열로 바꾸는 함수들. 메시가 정확히 대칭인 방향만 (좌우, 상하, 축 방향)"""
    from scipy.spatial import cKDTree
    key = {tuple(sorted(q)): i for i, q in enumerate(Q2.tolist())}
    out = []
    for k in (0, 1):
        M = X2.copy()
        M[:, k] = 2 * center[k] - M[:, k]
        d, p = cKDTree(X2).query(M)
        if d.max() < 1e-3:
            twin = np.array([key.get(tuple(sorted(q)), -1) for q in p[Q2].tolist()])
            if twin.min() >= 0:
                out.append(lambda A, t=twin: A[t])
    if np.abs(levels + levels[::-1] - levels[0] - levels[-1]).max() < 1e-3:
        out.append(lambda A: A[:, ::-1])
    return out


def _thin_walls(frac, wall, nbr):
    """버리면 벽이 통째로 사라지는 칸 : 얇은 벽이나 판이 가로지르는데, 벽 양옆 칸에는 재료가 더 적어서 대신할 칸이 없는 곳"""
    m, nz = frac.shape
    f = np.full((m + 1, nz + 2), -1.0)                         # 마지막 줄, 위아래 끝 = 바깥
    f[:m, 1:-1] = frac + 1e-9 * np.arange(m)[:, None]          # 벽이 두 칸에 똑같이 걸치면 한쪽만
    me, keep = f[:m, 1:-1], np.zeros((m, nz), bool)
    for d in range(3):
        a, b = (f[nbr[:, d], 1:-1], f[nbr[:, d + 2], 1:-1]) if d < 2 else (f[:m, :-2], f[:m, 2:])
        top = np.maximum(a, b)
        keep |= wall[:, :, d] & (top < me) & (top < 0.5) & (me + np.maximum(a, 0) + np.maximum(b, 0) > 0.15)
    return keep


def _smoothest(frac, thr, must, X2, Q2, nbr, levels, stiff):
    """칸 고르기 : 거의 찬 칸(80 % 이상)은 넣고 거의 빈 칸(20 % 이하)은 빼고, 그 사이는 계단이 가장 매끈해지게.
    비용 = 잘못 넣거나 뺀 부피 + stiff * 계단 면 넓이.  최소 절단(min-cut)으로 비용이 가장 작은 조합을 정확히 구한다"""
    from scipy.sparse import csr_matrix
    try:
        from scipy.sparse.csgraph import breadth_first_order, maximum_flow
    except ImportError:                            # scipy 1.4 미만 : 칸마다 따로 반올림
        return must | (frac >= thr)
    m, nz = frac.shape
    x, y, dz = X2[Q2][:, :, 0], X2[Q2][:, :, 1], np.diff(levels)
    area = 0.5 * np.abs((x * np.roll(y, -1, 1) - y * np.roll(x, -1, 1)).sum(1))
    side = np.hypot(x - np.roll(x, -1, 1), y - np.roll(y, -1, 1))
    on = must | (frac >= 0.8)
    free = ~on & (frac > 0.2)
    if not free.any():
        return on
    num = np.full((m + 1, nz + 2), -1, np.int64)               # 애매한 칸 번호. 나머지는 -1 (빠짐) / -2 (들어감)
    num[:m, 1:-1][on] = -2
    num[:m, 1:-1][free] = np.arange(free.sum())
    q, k = np.nonzero(free)
    gain = 2.0 * (frac[free] - thr) * area[q] * dz[k]           # 넣으면 줄어드는 부피 오차
    src, snk, pairs = np.maximum(gain, 0), np.maximum(-gain, 0), []
    for d in range(6):
        other = num[nbr[q, d], k + 1] if d < 4 else num[q, k + (0 if d == 4 else 2)]
        cost = stiff * (side[q, d] * dz[k] if d < 4 else area[q])
        src += np.where(other == -2, cost, 0)
        snk += np.where(other == -1, cost, 0)
        e = other >= 0
        pairs.append((np.nonzero(e)[0], other[e], cost[e]))
    n, i, j, c = len(q), *(np.concatenate(t) for t in zip(*pairs))
    S, T, a = n, n + 1, np.arange(n)
    cap = csr_matrix((np.round(1e4 * np.r_[c, src, snk]).astype(np.int32), (np.r_[i, np.full(n, S), a], np.r_[j, a, np.full(n, T)])),
                     shape=(n + 2, n + 2))
    r = maximum_flow(cap, S, T)
    left = (cap - (r.flow if hasattr(r, "flow") else r.residual)).tocsr()
    left.data[left.data < 0] = 0
    left.eliminate_zeros()
    pick = breadth_first_order(left, S, return_predecessors=False)
    on = on.copy()
    on[q[pick[pick < n]], k[pick[pick < n]]] = True
    return on


def choose_cells(frac, wall, thr, X2, Q2, levels, images, stiff):
    """형상을 이루는 칸 고르기 + 정리. CAD 가 대칭인 방향은 고른 칸도 정확히 대칭으로 맞춘다. stiff(mm) : 계단을 매끈하게 하는 세기"""
    images = [m for m in images if (np.abs(frac - m(frac)) > 0.3).sum() <= 0.002 * (frac > 0).sum()]
    for m in images:                               # 계산 오차로 한쪽만 0.5 를 넘는 일이 없게 거울 짝과 평균
        g = m(frac)
        frac = np.where(np.abs(frac - g) < 0.3, 0.5 * (frac + g), frac)
    nbr = _quad_neighbors_2d(Q2)
    thin = _thin_walls(frac, wall, nbr)
    for m in images:
        thin |= m(thin)
    sel, added, dropped = clean_columns(_smoothest(frac, thr, thin, X2, Q2, nbr, levels, stiff), frac, X2, Q2)
    for _ in range(4 if images else 0):            # 정리하면서 더한 칸도 거울 짝에 똑같이
        s = sel.copy()
        for m in images:
            s |= m(s)
        s, more, _ = clean_columns(s, frac, X2, Q2)
        if (s == sel).all():
            break
        sel, added = s, added + more
    return sel, added, dropped, len(images)


def _quad_neighbors_2d(Q2):
    """2D 사각형의 변 k (k, k+1) 건너편 사각형 (-1 = 바깥 경계)"""
    m = len(Q2)
    e = np.concatenate([Q2[:, [0, 1]], Q2[:, [1, 2]], Q2[:, [2, 3]], Q2[:, [3, 0]]])
    q = np.tile(np.arange(m), 4)
    slot = np.repeat(np.arange(4), m)
    es = np.sort(e, 1)
    o = np.lexsort((es[:, 1], es[:, 0]))
    es, q, slot = es[o], q[o], slot[o]
    same = np.nonzero(np.all(es[1:] == es[:-1], axis=1))[0]
    nbr = -np.ones((m, 4), np.int64)
    nbr[q[same], slot[same]] = q[same + 1]
    nbr[q[same + 1], slot[same + 1]] = q[same]
    return nbr


def build_columns(sel, X2, Q2, znodes, ax):
    """고른 칸 -> 헥사 (좌표, 연결), 겉면 사각형 (바깥 방향)과 법선, 절점마다 (단면 절점 번호, 층 경계 번호)"""
    m, nz = sel.shape
    o = [k for k in range(3) if k != ax]
    qi, ki = np.nonzero(sel)
    L = nz + 1
    ids = np.concatenate([Q2[qi] * L + ki[:, None], Q2[qi] * L + ki[:, None] + 1], axis=1)
    used = np.unique(ids)
    remap = -np.ones(len(X2) * L, np.int64)
    remap[used] = np.arange(len(used))
    conn = remap[ids]
    X = np.zeros((len(used), 3))
    X[:, o[0]] = X2[used // L, 0]
    X[:, o[1]] = X2[used // L, 1]
    X[:, ax] = znodes[used % L]
    if hex_volume(X, conn[:1])[0] < 0:
        conn = conn[:, [0, 3, 2, 1, 4, 7, 6, 5]]
    nbr = _quad_neighbors_2d(Q2)
    faces, owner = [], []
    for k in range(4):
        nb = nbr[qi, k]
        ext = (nb < 0) | ~sel[np.maximum(nb, 0), ki]
        a, b = Q2[qi[ext], k], Q2[qi[ext], (k + 1) % 4]
        kk = ki[ext]
        faces.append(np.stack([a * L + kk, b * L + kk, b * L + kk + 1, a * L + kk + 1], 1))
        owner.append(np.nonzero(ext)[0])
    below = (ki == 0) | ~sel[qi, np.maximum(ki - 1, 0)]
    faces.append(Q2[qi[below]] * L + ki[below][:, None])
    owner.append(np.nonzero(below)[0])
    above = (ki == nz - 1) | ~sel[qi, np.minimum(ki + 1, nz - 1)]
    faces.append(Q2[qi[above]] * L + ki[above][:, None] + 1)
    owner.append(np.nonzero(above)[0])
    quads = remap[np.vstack(faces)]
    own = np.concatenate(owner)
    fc = X[quads].mean(axis=1)
    cc = X[conn[own]].mean(axis=1)
    nrm = np.cross(X[quads[:, 2]] - X[quads[:, 0]], X[quads[:, 3]] - X[quads[:, 1]])
    flip = np.einsum("ij,ij->i", nrm, fc - cc) < 0
    quads[flip] = quads[flip][:, ::-1]
    nrm[flip] *= -1
    qn = nrm / np.maximum(np.linalg.norm(nrm, axis=1), 1e-12)[:, None]
    return X, conn, quads, qn, np.stack([used // L, used % L], 1)


# ---------------------------------------------------------------------------
# 3) 경계층을 넣고 CAD 에 붙이기
# ---------------------------------------------------------------------------
def _quad_neighbors(quads):
    """겉면 사각형의 변 k (k, k+1) 건너편 사각형 (없으면 자기 자신)"""
    nq = len(quads)
    e = np.concatenate([quads[:, [k, (k + 1) % 4]] for k in range(4)])
    q, slot = np.tile(np.arange(nq), 4), np.repeat(np.arange(4), nq)
    es = np.sort(e, 1)
    o = np.lexsort((es[:, 1], es[:, 0]))
    es, q, slot = es[o], q[o], slot[o]
    same = np.nonzero(np.all(es[1:] == es[:-1], axis=1))[0]
    nbr = np.repeat(np.arange(nq)[:, None], 4, 1)
    nbr[q[same], slot[same]] = q[same + 1]
    nbr[q[same + 1], slot[same + 1]] = q[same]
    return nbr


def adjacency(edges, n):
    """절점 이웃 행렬 (변으로 이어지면 1) 과 겹치지 않는 변 목록"""
    from scipy.sparse import coo_matrix
    e = np.unique(np.sort(edges, 1), axis=0)
    e = e[e[:, 0] != e[:, 1]]
    A = coo_matrix((np.ones(2 * len(e)), (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), shape=(n, n)).tocsr()
    return A, e


def assign_labels(X, quads, qn, SQ, iters=4):
    """계단면 사각형마다 마주보는 CAD 패치 (법선이 같은 쪽을 보는 가장 가까운 면). 혼자 튀는 것은 이웃 다수결로"""
    nq = len(quads)
    _, _, ti = SQ.closest(X[quads].mean(axis=1), k=16, ndir=qn, ncos=0.05)
    lab, nbr = SQ.patch[ti], _quad_neighbors(quads)
    for _ in range(iters):
        L = lab[nbr]
        votes = np.stack([(L == L[:, k:k + 1]).sum(1) for k in range(4)], 1)
        k = np.argmax(votes, 1)
        lone = ((L == lab[:, None]).sum(1) == 0) & (votes[np.arange(nq), k] >= 2)
        if not lone.any():
            break
        lab = np.where(lone, L[np.arange(nq), k], lab)
    return lab


def _add_layer(X, conn, quads, qn, lab, p, root, offs):
    """패치 p 의 겉면에만 헥사를 한 겹 씌운다. 패치 경계(모서리)에서는 그 겹의 옆면이 이웃 패치의 겉면이 된다.
    -> 패치마다 따로 씌우면 모서리를 따라 반듯한 요소 줄이 생긴다.
    root, offs : 새 절점마다 (처음 계단면 절점 번호, 어떤 패치들의 층으로 생겼는지)"""
    sel = lab == p
    Q, nodes, N = quads[sel], np.unique(quads[sel]), len(X)
    copy = np.full(N, -1, np.int64)
    copy[nodes] = N + np.arange(len(nodes))
    X = np.vstack([X, X[nodes]])
    root = np.concatenate([root, root[nodes]])
    offs = offs + [offs[n] + (p,) for n in nodes.tolist()]
    conn = np.vstack([np.where(copy[conn] >= 0, copy[conn], conn), np.hstack([copy[Q], Q])])
    nbr, qi = _quad_neighbors(quads), np.nonzero(sel)[0]
    side, slab, sqn = [], [], []
    for k in range(4):
        nb = nbr[qi, k]
        m = lab[nb] != p
        a, b = quads[qi[m], k], quads[qi[m], (k + 1) % 4]
        side.append(np.stack([copy[a], copy[b], b, a], 1))
        slab.append(lab[nb[m]])
        sqn.append(qn[nb[m]])
    rest = quads[~sel]
    quads = np.vstack([Q, np.where(copy[rest] >= 0, copy[rest], rest)] + side)
    return (X, conn, quads, np.vstack([qn[sel], qn[~sel]] + sqn), np.concatenate([lab[sel], lab[~sel]] + slab), root, offs)


class Boundary:
    """겉면 절점의 제자리. cls : 0 = CAD 면 위, 1 = 모서리선 위, 2 = 꼭짓점, -1 = 안쪽 절점"""

    def __init__(self, X, quads, lab, surf, h):
        self.SQ, self.CQ, self.h, self.quads, self.qlab = surf.SQ, surf.CQ, h, quads, lab
        N = len(X)
        self.B = np.unique(quads)
        # 절점마다 닿아 있는 패치 (많이 닿은 순) : l1 첫째, l2 둘째
        pr, cnt = np.unique(np.stack([quads.ravel(), np.repeat(lab, 4)], 1), axis=0, return_counts=True)
        o = np.lexsort((-cnt, pr[:, 0]))
        node, labs = pr[o, 0], pr[o, 1]
        first = np.r_[True, node[1:] != node[:-1]]
        second = np.r_[False, (node[1:] == node[:-1]) & first[:-1]]
        self.l1, l2 = np.full(N, -1, np.int64), np.full(N, -1, np.int64)
        self.l1[node[first]], l2[node[second]] = labs[first], labs[second]
        n_patch = np.bincount(node, minlength=N)
        self.cls, self.ckey, self.cpos = np.full(N, -1, np.int64), np.full(N, -1, np.int64), np.zeros((N, 3))
        self.cls[self.B] = 0
        if len(self.CQ.trees):
            two = self.B[n_patch[self.B] >= 2]              # 두 패치에 걸친 절점 -> 그 사이 모서리선
            key = self.CQ.key(self.l1[two], l2[two])
            ok = self.CQ.has(key)
            self.cls[two[ok]], self.ckey[two[ok]] = 1, key[ok]
            self._corners(X, self.B[n_patch[self.B] >= 3], l2, *surf.corners)
        self.A, E = adjacency(np.concatenate([quads[:, [k, (k + 1) % 4]] for k in range(4)]), N)
        same = (self.cls[E] == 1).all(1) & (self.ckey[E[:, 0]] == self.ckey[E[:, 1]])
        self.Ac = adjacency(E[same], N)[0] if same.any() else None

    def _corners(self, X, nodes, l2, pos, patches):
        """세 패치 이상에 걸친 절점 -> 가장 가까운 CAD 꼭짓점 (한 꼭짓점에 하나만)"""
        if not len(pos) or not len(nodes):
            return
        from scipy.spatial import cKDTree
        d, j = cKDTree(pos).query(X[nodes])
        taken = set()
        for i in np.argsort(d, kind="stable"):
            n, c = nodes[i], int(j[i])
            if d[i] <= self.h and c not in taken and self.l1[n] in patches[c] and l2[n] in patches[c]:
                taken.add(c)
                self.cls[n], self.cpos[n] = 2, pos[c]

    def project(self, X, nodes=None):
        """겉면 절점을 제자리(면 / 모서리선 / 꼭짓점)로"""
        nodes = self.B if nodes is None else nodes
        Y, c = X.copy(), self.cls[nodes]
        s = nodes[c == 0]
        if len(s):
            y, d, _ = self.SQ.closest(X[s], k=12, patch=self.l1[s])
            far = d > self.h
            if far.any():
                y[far] = self.SQ.closest(X[s[far]], k=12)[0]
            Y[s] = y
        s = nodes[c == 1]
        if len(s):
            y, d = self.CQ.closest(X[s], self.ckey[s])
            far = ~np.isfinite(d) | (d > 0.6 * self.h)
            if far.any():
                y[far] = self.SQ.closest(X[s[far]], k=12, patch=self.l1[s[far]])[0]
            Y[s] = y
        s = nodes[c == 2]
        Y[s] = self.cpos[s]
        return Y

    def part(self, nodes, local):
        """절점 일부만 담은 작은 Boundary (국부 펴기용). local : 전체 번호 -> 작은 번호 (-1 = 없음)"""
        b, q = copy.copy(self), local[self.quads]
        m = (q >= 0).all(1)
        b.quads, b.qlab = q[m], self.qlab[m]
        b.cls, b.l1, b.ckey, b.cpos = self.cls[nodes], self.l1[nodes], self.ckey[nodes], self.cpos[nodes]
        b.B = np.nonzero(b.cls >= 0)[0]
        return b

    def release(self, nodes):
        """이 절점들을 모서리선/꼭짓점에서 풀어 면 위에서 미끄러지게. 푼 개수"""
        n = nodes[self.cls[nodes] > 0]
        self.cls[n] = 0
        return len(n)

    def smooth(self, X, iters, lam=0.5):
        """겉면 절점을 이웃의 가운데로 조금씩 (면 절점은 면 위에서, 모서리선 절점은 선을 따라)"""
        n = np.maximum(np.asarray(self.A.sum(1)).ravel(), 1)[:, None]
        sB, cB = self.B[self.cls[self.B] == 0], np.zeros(0, np.int64)
        if self.Ac is not None:
            nc = np.asarray(self.Ac.sum(1)).ravel()
            cB = self.B[(self.cls[self.B] == 1) & (nc[self.B] > 0)]
        for _ in range(iters):
            Xn = X.copy()
            Xn[sB] += lam * ((self.A @ X) / n - X)[sB]
            if len(cB):
                Xn[cB] += lam * ((self.Ac @ X)[cB] / nc[cB][:, None] - X[cB])
            X = self.project(Xn)
        return X


def _wall_thickness(X, n):
    """겉면 절점마다 반대쪽을 보는 가장 가까운 겉면 절점까지 거리 (얇은 막의 두께)"""
    from scipy.spatial import cKDTree
    d, j = cKDTree(X).query(X, k=int(min(32, len(X))))
    return np.where(np.einsum("ijk,ik->ij", n[j], n) < -0.3, d, np.inf).min(axis=1)


def _curvature(X, B, n, bnd):
    """겉면 절점의 곡률 근사 : 이웃과의 법선 차이 / 거리 의 최대"""
    full = np.zeros((len(X), 3))
    full[B] = n
    A, k = bnd.A.tocoo(), np.zeros(len(X))
    np.maximum.at(k, A.row, np.linalg.norm(full[A.row] - full[A.col], axis=1)
                  / np.maximum(np.linalg.norm(X[A.row] - X[A.col], axis=1), 1e-9))
    return k[B]


def end_distance(sel, Q2, vl):
    """절점이 끝면에서 먼 정도 (0 ~ 1) : 바로 옆 층까지 0 (CAD 를 따라 휘어야 함), 3 층 이상 떨어지면 1"""
    p = np.pad(sel, ((0, 0), (1, 1)))
    face = p[:, 1:] != p[:, :-1]                            # 그 사각형의 그 높이에 끝면이 있는지
    at = np.zeros((int(Q2.max()) + 1, face.shape[1]), bool)
    for k in range(4):
        np.logical_or.at(at, Q2[:, k], face)
    d = np.where(at, 0, 99)
    for k in range(1, d.shape[1]):
        d[:, k] = np.minimum(d[:, k], d[:, k - 1] + 1)
        d[:, -1 - k] = np.minimum(d[:, -1 - k], d[:, -k] + 1)
    return np.clip((d - 1) / 2.0, 0.0, 1.0)[vl[:, 0], vl[:, 1]]


def wrap(X, conn, quads, qn, surf, h, layer=0.4, slide=8):
    """계단 모양 덩어리에 경계층을 씌우고 CAD 에 붙인다 -> (좌표, 연결, Boundary, 절점의 뿌리 번호, 미끄러지기 전 자리)
    layer : 경계층 두께 (요소크기 배수). 얇은 막이나 많이 휜 곳은 더 얇게"""
    lab = assign_labels(X, quads, qn, surf.SQ)
    n0, E = len(X), conn[:, np.array(HEX_EDGES).ravel()].reshape(-1, 2)
    cell = np.full(n0, np.inf)                              # 절점에 붙은 칸 모서리의 최소 길이
    np.minimum.at(cell, E.ravel(), np.repeat(np.linalg.norm(X[E[:, 0]] - X[E[:, 1]], axis=1), 2))
    root, offs = np.arange(n0), [()] * n0
    for p in np.argsort(-np.bincount(lab), kind="stable").tolist():
        if (lab == p).any():
            X, conn, quads, qn, lab, root, offs = _add_layer(X, conn, quads, qn, lab, p, root, offs)
    N, bnd = len(X), Boundary(X, quads, lab, surf, h)
    nb = np.zeros((N, 3))                                   # 계단면 법선의 절점 평균
    np.add.at(nb, quads.ravel(), np.repeat(qn, 4, axis=0))
    nb /= np.maximum(np.linalg.norm(nb, axis=1), 1e-12)[:, None]
    n_off = np.array([len(o) for o in offs])
    outer = bnd.B[n_off[bnd.B] == 0]                        # 맨 바깥 절점 -> CAD 로
    X = bnd.project(X, outer)
    t = np.zeros(N)
    t[outer] = np.maximum(np.minimum.reduce([np.full(len(outer), layer * h), 0.3 * _wall_thickness(X[outer], nb[outer]),
                                             0.45 / np.maximum(_curvature(X, outer, nb[outer], bnd), 1e-9),
                                             0.35 * cell[outer]]), 0.03 * h)
    # 안쪽으로 복사된 절점 = 뿌리 절점에서, 자기를 만든 패치들의 안쪽 방향으로 두께만큼
    c = np.nonzero(n_off)[0]
    cc, pp = np.repeat(c, n_off[c]), np.array([q for i in c.tolist() for q in offs[i]], np.int64)
    pair, inv = np.unique(np.stack([root[cc], pp], 1), axis=0, return_inverse=True)

    def put(X, nodes):
        nr = surf.SQ.nrm[surf.SQ.closest(X[pair[:, 0]], k=12, patch=pair[:, 1])[2]].copy()
        nr[_dot(nr, nb[pair[:, 0]]) < 0] *= -1
        D = np.zeros((N, 3))
        np.add.at(D, cc, nr[inv.reshape(-1)])
        X = X.copy()
        X[nodes] = X[root[nodes]] - t[root[nodes]][:, None] * D[nodes]
        return X

    on = np.zeros(N, bool)
    on[bnd.B] = True
    X = put(X, c)
    if on[c].any():
        X = bnd.project(X, c[on[c]])
    first = X
    if slide:
        X = put(bnd.smooth(X, slide), c[~on[c]])
    return X, conn, bnd, root, first
