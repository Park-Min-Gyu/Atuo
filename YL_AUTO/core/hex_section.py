# -*- coding: utf-8 -*-
"""
hex_section.py : [v29] 자동 헥사 2 단계 - 단면(축 방향에서 내려다본 그림자)을 반듯한 사각형으로 나누기

  1) 윤곽    : 그림자의 바깥선과 구멍선을 매끈한 곡선으로 뽑는다 (outline)
  2) 안내선  : 단면 안쪽에서 요소 줄이 따라가면 좋은 선 = 가운데 단면의 벽 + CAD 모서리선 (guide_lines)
  3) 대칭    : 좌우나 상하가 같으면 반쪽 또는 1/4 만 나누고 거울로 펼친다 -> 메시도 정확히 대칭
  4) 점 간격 : 곧은 곳은 넓게, 둥근 곳은 촘촘하게. 마주보는 선끼리는 점을 맞춰서 줄이 곧게 이어지게 한다
  5) 고르기  : 약 30 가지 조건으로 나눠 보고 (한 번에 0.1~0.5 초) 벌점이 가장 낮은 것을 쓴다 (best_sections)

벌점 = 불규칙 절점(요소가 4 개가 아닌 수로 모이는 점) + 찌그러진 사각형 + 윤곽에서 어긋난 넓이.
작을수록 바둑판처럼 반듯하고 CAD 를 잘 따라간다.
"""
from __future__ import annotations

import re

import numpy as np


def gmsh_problem() -> str:
    """단면을 나눌 gmsh 를 쓸 수 없으면 그 까닭, 쓸 수 있으면 빈 글"""
    try:
        import gmsh
        ver = str(gmsh.__version__)
    except ModuleNotFoundError:
        return "gmsh 가 설치되어 있지 않음"
    except Exception as e:
        return f"gmsh 를 불러오지 못함 ({type(e).__name__}: {e})"
    nums = [int(k) for k in re.findall(r"\d+", ver)[:2]]
    return f"gmsh {ver} 은 오래된 버전 (4.10 이상 필요, 4.14 이상 권장)" if nums and nums < [4, 10] else ""


# ---------------------------------------------------------------------------
# 2D 도구
# ---------------------------------------------------------------------------
def simplify(P, eps):
    """꺾은선에서 없어도 되는 점 빼기 (Douglas-Peucker). 원래 선에서 eps 이상 벗어나지 않음"""
    keep = np.zeros(len(P), bool)
    keep[0] = keep[-1] = True
    stack = [(0, len(P) - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        ab, Q = P[b] - P[a], P[a + 1:b] - P[a]
        L = float(np.hypot(*ab))
        d = np.hypot(Q[:, 0], Q[:, 1]) if L < 1e-12 else np.abs(ab[0] * Q[:, 1] - ab[1] * Q[:, 0]) / L
        i = int(np.argmax(d))
        if d[i] > eps:
            keep[a + 1 + i] = True
            stack += [(a, a + 1 + i), (a + 1 + i, b)]
    return P[keep]


def simplify_loop(P, eps):
    """닫힌 선 (마지막 점은 첫 점과 다름) : 두 토막으로 나눠 줄임"""
    k = len(P) // 2
    return np.vstack([simplify(P[:k + 1], eps)[:-1], simplify(np.vstack([P[k:], P[:1]]), eps)[:-1]])


def poly_area(Q):
    """부호 있는 넓이 (반시계면 +)"""
    return 0.5 * float(np.sum(Q[:, 0] * np.roll(Q[:, 1], -1) - np.roll(Q[:, 0], -1) * Q[:, 1]))


def in_poly(p, Q):
    x, y = p
    xi, yi = Q[:, 0], Q[:, 1]
    xj, yj = np.roll(xi, 1), np.roll(yi, 1)
    c = ((yi > y) != (yj > y)) & (x < (xj - xi) * (y - yi) / np.where(yj - yi == 0, 1e-300, yj - yi) + xi)
    return bool(np.count_nonzero(c) % 2)


def in_material(p, regions):
    """점이 재료 안인지 -> 영역 번호 (아니면 -1)"""
    for r, (outer, holes) in enumerate(regions):
        if in_poly(p, outer) and not any(in_poly(p, q) for q in holes):
            return r
    return -1


def dense(P, closed=False, step=0.1):
    """선을 step 간격의 촘촘한 점으로"""
    C = np.vstack([P, P[:1]]) if closed else np.asarray(P, float)
    out = []
    for a, b in zip(C[:-1], C[1:]):
        n = max(1, int(np.ceil(np.hypot(*(b - a)) / step)))
        out.append(a + (b - a) * (np.arange(n) / n)[:, None])
    if not closed:
        out.append(C[-1:])
    return np.vstack(out)


def length(P, closed=False):
    C = np.vstack([P, P[:1]]) if closed else P
    return float(np.hypot(*np.diff(C, axis=0).T).sum())


def contours(grid, lo, cell):
    """0/1 (또는 흐린) 격자의 0.5 등고선"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    m = np.pad(grid.astype(float), 2)
    xs, ys = (lo[k] + (np.arange(m.shape[k]) - 1.5) * cell for k in (0, 1))
    fig = plt.figure()
    try:
        cs = plt.contour(xs, ys, m.T, levels=[0.5])
        if getattr(cs, "allsegs", None) is not None:
            return [np.asarray(s) for s in cs.allsegs[0]]
        out = []                                   # 새 matplotlib : 경로 하나에 여러 토막
        for path in cs.get_paths():
            v, c = path.vertices, path.codes
            st = [0, len(v)] if c is None else list(np.nonzero(c == 1)[0]) + [len(v)]
            out += [v[a:b] for a, b in zip(st[:-1], st[1:])]
        return out
    finally:
        plt.close(fig)


def _runs(D, closed, ok):
    """촘촘한 선 D 에서 ok 인 토막들. 닫힌 선이 통째로 ok 면 닫힌 채로"""
    if ok.all():
        return [np.vstack([D, D[:1]]) if closed else D]
    if closed:                                     # ok 가 아닌 점에서 시작하게 돌려 두면 토막이 이음새에서 끊기지 않음
        k = int(np.argmin(ok))
        D, ok = np.roll(D, -k, axis=0), np.roll(ok, -k)
    e = np.flatnonzero(np.diff(np.r_[False, ok, False].astype(int)))
    return [D[a:b] for a, b in zip(e[::2], e[1::2]) if b - a > 1]


def far_runs(D, closed, tree, gap):
    """촘촘한 선 D 중에서 tree 의 점들과 gap 보다 멀리 떨어진 토막들"""
    return _runs(D, closed, tree.query(D)[0] > gap)


# ---------------------------------------------------------------------------
# 1) 윤곽
# ---------------------------------------------------------------------------
def outline(geo, res=0.1):
    """축 방향 그림자의 경계 [(바깥선, [구멍선, ...]), ...] 와 그림자 격자.
    그림자는 res(mm) 격자라 그대로 쓰면 윤곽이 계단이 된다 -> 살짝 흐리게 한 뒤 등고선을 뽑아 매끈하게"""
    from scipy import ndimage
    from core import shape_general
    h, o = geo.h, [k for k in range(3) if k != geo.axis]
    fp = shape_general.footprint(geo.V[geo.F][:, :, o], res)
    soft = ndimage.gaussian_filter(np.pad(fp["grid"].astype(float), 4), 1.2)
    loops = []
    for s in contours(soft, fp["lo"] - 4 * fp["cell"], fp["cell"]):
        P = s[:-1] if np.allclose(s[0], s[-1]) else s
        if len(P) < 8:
            continue
        Q = simplify_loop(P, 0.12 * res)
        a = poly_area(Q)
        if abs(a) >= 0.5 * h * h:                  # 요소보다 작은 구멍이나 조각은 무시
            loops.append(Q if a > 0 else Q[::-1])
    depth = [sum(in_poly(L[0], M) for j, M in enumerate(loops) if j != i) for i, L in enumerate(loops)]
    regions = []
    for i, d in enumerate(depth):
        if d % 2 == 0:
            regions.append((loops[i], [loops[j][::-1] for j, e in enumerate(depth)
                                       if e == d + 1 and in_poly(loops[j][0], loops[i])]))
    return regions, fp


# ---------------------------------------------------------------------------
# 2) 안내선
# ---------------------------------------------------------------------------
def _edge_chains(E):
    """선분 목록 (점 번호 쌍) -> 이어진 사슬 목록 (갈라지는 점에서 끊음, 닫힌 사슬은 처음 = 끝)"""
    from collections import defaultdict
    adj = defaultdict(list)
    for k, (a, b) in enumerate(E):
        adj[int(a)].append((int(b), k))
        adj[int(b)].append((int(a), k))
    used, out = np.zeros(len(E), bool), []
    for v0 in [v for v, nb in adj.items() if len(nb) != 2] + list(adj):
        for v1, k in adj[v0]:
            if used[k]:
                continue
            used[k] = True
            ch = [v0, v1]
            while len(adj[ch[-1]]) == 2 and ch[-1] != v0:
                nxt = [(w, q) for w, q in adj[ch[-1]] if not used[q]]
                if not nxt:
                    break
                used[nxt[0][1]] = True
                ch.append(nxt[0][0])
            out.append(ch)
    return out


def guide_lines(geo, regions, fp, sep=0.6):
    """단면 안쪽에서 요소 줄이 따라가면 좋은 선 [점들, ...] (닫힌 선은 처음 = 끝)
      - 가운데 단면의 벽 : 예) 얇은 바깥 링의 옆면 (끝의 립이 더 튀어나와 있으면 그림자 윤곽에는 안 보임)
      - 위에서 내려다본 CAD 모서리선 : 예) 링 테두리, 패드 윤곽
    윤곽이나 먼저 고른 선과 sep(mm) 안에 있는 부분은 뺀다."""
    from scipy.spatial import cKDTree
    V, h, ax, feat_v = geo.V, geo.h, geo.axis, geo.patches[0]["feat_v"]
    o = [k for k in range(3) if k != ax]
    pts = [dense(Q, True) for outer, holes in regions for Q in [outer] + holes]
    lines = []
    # 가운데 단면의 벽
    ii, jj = np.nonzero(fp["grid"])
    z = 0.5 * (V[:, ax].min() + V[:, ax].max()) + 0.013 * h
    mask = np.zeros_like(fp["grid"])
    mask[ii, jj] = geo.inside_at(fp["lo"] + (np.stack([ii, jj], 1) + 0.5) * fp["cell"], z)
    tree = cKDTree(np.vstack(pts))
    for s in contours(mask, fp["lo"], fp["cell"]):
        if len(s) < 8:
            continue
        closed = np.allclose(s[0], s[-1])
        D = dense(simplify_loop(s[:-1], 0.04) if closed else simplify(s, 0.04), closed)
        whole = closed and (tree.query(D)[0] > 0.5).all()
        for R in (far_runs(D, closed, tree, 0.5 if whole else 1.0)):
            if (abs(poly_area(R)) > h * h) if whole else (length(R) >= 2 * h):
                lines.append(simplify(R, 0.04))
    pts += [dense(L) for L in lines]
    # CAD 모서리선 : 축과 나란한 것(내려다보면 점)은 빼고, 긴 것부터
    fv = np.asarray(feat_v, np.int64).reshape(-1, 2)
    d3 = V[fv[:, 0]] - V[fv[:, 1]]
    fv = fv[np.linalg.norm(d3[:, o], axis=1) > 0.3 * np.maximum(np.linalg.norm(d3, axis=1), 1e-12)]
    cand = []
    for ch in _edge_chains(fv):
        closed = len(ch) > 3 and ch[0] == ch[-1]
        P = V[np.asarray(ch[:-1] if closed else ch)][:, o]
        if length(P, closed) >= 3 * sep:
            cand.append((length(P, closed), closed, P))
    for _, closed, P in sorted(cand, key=lambda t: -t[0]):
        for R in far_runs(dense(P, closed), closed, cKDTree(np.vstack(pts)), sep):
            whole = closed and np.allclose(R[0], R[-1])
            if (abs(poly_area(R)) >= 4 * sep * sep) if whole else (length(R) >= 3 * sep):
                lines.append(simplify(R, 0.04))
                pts.append(R)
    return lines


def end_walls(geo, regions, fp, lines, gap=0.6):
    """[v30] 끝 쪽에만 있는 얇은 살의 안쪽 벽 (예: 웹보다 더 나온 바깥 링). 가운데 단면에는 안 보인다.
    축 방향으로 h / 2 떨어진 두 높이에 똑같이 나타나는 윤곽만 벽으로 보고 (비스듬한 끝면의 단면선은 높이마다 달라짐),
    형상 윤곽이나 이미 있는 안내선에서 gap ~ 1.25 h 떨어진 곳만 긴 것부터 고른다"""
    from scipy.spatial import cKDTree
    h, ax = geo.h, geo.axis
    ii, jj = np.nonzero(fp["grid"])
    a, b = geo.lo[ax] + 0.2 * h, geo.hi[ax] - 0.2 * h
    z = np.linspace(a, b, int(np.clip(4 * (b - a) / h, 4, 240)) + 1) + 0.013 * h
    skip = max(1, int(round(0.5 * h / (z[1] - z[0]))))
    solid = geo.inside_at(fp["lo"] + (np.stack([ii, jj], 1) + 0.5) * fp["cell"], z)
    have = [dense(Q, True) for outer, holes in regions for Q in [outer] + holes] + [dense(L) for L in lines]
    tree, cand, old = cKDTree(np.vstack(have)), [], [None] * len(z)
    for k in range(len(z)):
        mask = np.zeros_like(fp["grid"])
        mask[ii, jj] = solid[:, k]
        loops = [(np.allclose(s[0], s[-1]), s) for s in contours(mask, fp["lo"], fp["cell"]) if len(s) >= 8]
        loops = [(c, dense(s[:-1] if c else s, c)) for c, s in loops]
        old[k] = cKDTree(np.vstack([D for _, D in loops])) if loops else None
        if k < skip or old[k - skip] is None:
            continue
        for closed, D in loops:
            d, near = tree.query(D)
            m = ((0.5 * (D + tree.data[near]) - fp["lo"]) / fp["cell"]).astype(int)      # 벽과 윤곽 사이가 재료인 곳만 (빈 곳이면 살이 아니라 턱)
            ok = (old[k - skip].query(D)[0] < 1.5 * fp["cell"]) & (d > gap) & (d < 1.25 * h) & mask[m[:, 0], m[:, 1]]
            cand += [R for R in _runs(D, closed, ok) if length(R) >= 2 * h]
    out = []
    for R in sorted(cand, key=lambda R: -length(R)):
        for T in far_runs(R, False, cKDTree(np.vstack(have)), gap):
            if length(T) >= 2 * h:
                out.append(simplify(T, 0.04))
                have.append(T)
    return out


# ---------------------------------------------------------------------------
# 3) 대칭
# ---------------------------------------------------------------------------
def mirror_axes(regions, ctr, tol):
    """윤곽이 직선 (좌표 k = ctr[k]) 에 대해 거울 대칭인 k 목록 (어긋남이 어디서나 tol 이하)"""
    from scipy.spatial import cKDTree
    B = np.vstack([dense(Q, True) for outer, holes in regions for Q in [outer] + holes])
    tree, out = cKDTree(B), []
    for k in (0, 1):
        M = B.copy()
        M[:, k] = 2 * ctr[k] - M[:, k]
        if tree.query(M)[0].max() < tol:
            out.append(k)
    return out


def clip_half(loops, lines, k, c):
    """윤곽 loops [(점들, 고정점 표시)] 과 안내선 lines 에서 좌표 k >= c 인 반쪽만 남기고 대칭선으로 닫는다.
    고정점 : 반드시 절점이 되어야 하는 점 (대칭선과 만나는 점)"""
    o = 1 - k
    side = lambda P: np.where(np.abs(P[:, k] - c) < 1e-7, 1e-7, P[:, k] - c)
    chains, keep = [], []
    for P, fix in loops:
        s, n = side(P), len(P)
        ins = s > 0
        if ins.all():
            keep.append((P, fix))
        for i in [i for i in range(n) if not ins[i] and ins[(i + 1) % n]]:
            j = (i + 1) % n
            pts, fx = [P[i] + (P[j] - P[i]) * s[i] / (s[i] - s[j])], [True]
            while ins[j]:
                pts.append(P[j])
                fx.append(bool(fix[j]))
                i, j = j, (j + 1) % n
            pts.append(P[i] + (P[j] - P[i]) * s[i] / (s[i] - s[j]))
            A = np.array(pts)
            A[0, k] = A[-1, k] = c
            chains.append((A, np.array(fx + [True])))
    # 대칭선 위에서 이웃한 끝점끼리 잇는다
    ends = sorted([(ch[0][e, o], i, e) for i, ch in enumerate(chains) for e in (0, -1)])
    if len(ends) % 2:
        raise RuntimeError("대칭선과 만나는 점이 홀수 개")
    pair = {}
    for a, b in zip(ends[0::2], ends[1::2]):
        pair[a[1:]], pair[b[1:]] = b[1:], a[1:]
    used = set()
    for i in range(len(chains)):
        run, cur = [], i
        while cur not in used:
            used.add(cur)
            run.append(chains[cur])
            cur, e = pair[(cur, -1)]
            if e != 0:
                raise RuntimeError("윤곽 방향이 맞지 않음")
        if run:
            keep.append((np.vstack([r[0] for r in run]), np.concatenate([r[1] for r in run])))
    half = []
    for L in lines:
        s, run = side(L), []
        for i in range(len(L)):
            if i and (s[i] > 0) != (s[i - 1] > 0):
                q = L[i - 1] + (L[i] - L[i - 1]) * s[i - 1] / (s[i - 1] - s[i])
                q[k] = c
                run.append(q)
                if s[i] <= 0:
                    half.append(np.array(run))
                    run = []
            if s[i] > 0:
                run.append(L[i])
        if len(run) > 1:
            half.append(np.array(run))
    # 안내선이 대칭선에 닿는 점은 윤곽에도 넣는다
    out = []
    for P, fix in keep:
        for q in (L[e] for L in half for e in (0, -1) if abs(L[e][k] - c) < 1e-9):
            for i in range(len(P)):
                a, b = P[i], P[(i + 1) % len(P)]
                if abs(a[k] - c) < 1e-9 and abs(b[k] - c) < 1e-9 and min(a[o], b[o]) + 1e-6 < q[o] < max(a[o], b[o]) - 1e-6:
                    P, fix = np.insert(P, i + 1, q, axis=0), np.insert(fix, i + 1, True)
                    break
        out.append((P, fix))
    return out, half


def unfold(X, Q, k, c):
    """반쪽 메시를 좌표 k = c 거울로 펼침 (대칭선 위 절점은 함께 씀)"""
    on = np.abs(X[:, k] - c) < 1e-6
    X = X.copy()
    X[on, k] = c
    twin = np.where(on, np.arange(len(X)), len(X) + np.cumsum(~on) - 1)
    M = X[~on].copy()
    M[:, k] = 2 * c - M[:, k]
    return np.vstack([X, M]), np.vstack([Q, twin[Q][:, ::-1]])


# ---------------------------------------------------------------------------
# 4) 점 간격
# ---------------------------------------------------------------------------
class Curve:
    """호 길이로 다루는 2D 선. corner = 꺾인 점의 호 길이 (반드시 절점이 됨)"""

    def __init__(self, P, fix=None, closed=True, win=0.5, deg=38.0):
        self.closed = closed
        self.C = np.vstack([P, P[:1]]) if closed else np.asarray(P, float)
        self.s = np.r_[0.0, np.cumsum(np.hypot(*np.diff(self.C, axis=0).T))]
        self.L = float(self.s[-1])
        self.corner = [0.0, self.L]
        if closed:
            si = self.s[:len(P)]
            d1, d2 = P - self.at(si - win), self.at(si + win) - P
            cs = (d1 * d2).sum(1) / np.maximum(np.linalg.norm(d1, axis=1) * np.linalg.norm(d2, axis=1), 1e-12)
            ang = np.degrees(np.arccos(np.clip(cs, -1, 1)))
            cor = [float(si[i]) for i in np.nonzero(fix)[0]] if fix is not None else []
            for i in np.argsort(-ang, kind="stable"):
                if ang[i] < deg:
                    break
                if all(min(abs(si[i] - c), self.L - abs(si[i] - c)) > 2.4 * win for c in cor):
                    cor.append(float(si[i]))
            self.corner = sorted(cor)

    def at(self, t):
        t = np.asarray(t, float)
        t = np.mod(t, self.L) if self.closed else np.clip(t, 0, self.L)
        return np.stack([np.interp(t, self.s, self.C[:, 0]), np.interp(t, self.s, self.C[:, 1])], -1)

    def spans(self):
        """꺾인 점 사이 구간들"""
        c = self.corner
        if not self.closed or not c:
            return [(0.0, self.L)]
        return [(a, b if b > a else b + self.L) for a, b in zip(c, c[1:] + c[:1])]

    def spacing(self, a, b, big, small, tol, turn, win=0.45, grow=0.45):
        """구간 안 위치별 점 간격 : 요소 변(간격의 반)이 곡선에서 tol 이상 벗어나지 않고, 변 하나가 turn 도 넘게 돌지 않게.
        small ~ big, 서서히 변함"""
        t = np.linspace(a, b, max(int(np.ceil((b - a) / 0.1)), 4) + 1)
        d = np.diff(self.at(t), axis=0)
        th = np.unwrap(np.arctan2(d[:, 1], d[:, 0]))
        tm = 0.5 * (t[1:] + t[:-1])
        dth = np.abs(np.interp(tm + win, tm, th) - np.interp(tm - win, tm, th))
        k = np.maximum(dth / np.maximum(np.minimum(tm + win, tm[-1]) - np.maximum(tm - win, tm[0]), 1e-6), 1e-6)      # 곡률
        s = np.clip(2.0 * np.minimum(np.sqrt(8.0 * tol / k), np.radians(turn) / k), small, big)
        step = grow * (tm[1] - tm[0])
        for i in range(1, len(s)):
            s[i] = min(s[i], s[i - 1] + step)
        for i in range(len(s) - 2, -1, -1):
            s[i] = min(s[i], s[i + 1] + step)
        return tm, s


def _split(tm, s, a, b, kmin=1):
    """간격 s 에 맞춰 a ~ b 를 나눈 위치 (a 포함, b 제외)"""
    f = np.r_[0.0, np.cumsum(np.full(len(tm), (b - a) / len(tm)) / s)]
    k = max(kmin, int(round(f[-1])))
    return np.interp(f[-1] * np.arange(k) / k, f, np.linspace(a, b, len(tm) + 1))


def place_points(curves, order, rule, match, inside):
    """선마다 절점 위치(호 길이). rule : Curve.spacing 에 줄 값 (big, small, tol, turn).
    먼저 나눈 선이 match*big 안에서 마주보면 그 점을 그대로 옮겨 와 줄을 맞춘다"""
    done, res, big = [], [None] * len(curves), rule[0]
    for ci in order:
        cv, cand = curves[ci], np.zeros(0)
        if done and match > 0:
            S = np.vstack(done)
            a, ab = cv.C[:-1], np.diff(cv.C, axis=0)
            l2 = np.maximum((ab ** 2).sum(1), 1e-300)
            t = np.clip(((S[:, None] - a[None]) * ab[None]).sum(2) / l2, 0, 1)
            q = a[None] + ab[None] * t[..., None]
            d = np.linalg.norm(S[:, None] - q, axis=2)
            j, r = np.argmin(d, 1), np.arange(len(S))
            ok = (d[r, j] < match * big) & (d[r, j] > 1e-6)
            if ok.any():                           # 사이가 재료인 경우만 (빈 틈을 건너 맞추지 않음)
                ok[ok] = [inside(p) for p in 0.5 * (S + q[r, j])[ok]]
            cand = np.sort(cv.s[j[ok]] + t[r, j][ok] * np.sqrt(l2[j[ok]]))
        ts = []
        for a, b in cv.spans():
            tm, s = cv.spacing(a, b, *rule)
            size = lambda x: np.interp(x, tm, s)
            cc = np.concatenate([cand, cand + cv.L]) if cv.closed else cand
            nodes = [a]
            for x in cc[(cc > a + 0.5 * size(a)) & (cc < b - 0.5 * size(b))]:
                if x - nodes[-1] >= 0.62 * size(0.5 * (x + nodes[-1])):
                    nodes.append(float(x))
            ring = cv.closed and not cv.corner and len(nodes) == 1         # 꺾인 점이 없는 고리는 최소 3 등분
            for u, v in zip(nodes, nodes[1:] + [b]):
                m = (tm > u) & (tm < v)
                ts.append(np.array([u]) if m.sum() < 2 else _split(tm[m], s[m], u, v, 3 if ring else 1))
        t = np.concatenate(ts)
        if not cv.closed:
            t = np.r_[t, cv.L]
        elif len(t) < 3:
            t = np.linspace(0, cv.L, 4)[:-1] + t[0]
        res[ci] = t
        done.append(cv.at(t))
    return res


# ---------------------------------------------------------------------------
# 5) 사각형 나누기와 고르기
# ---------------------------------------------------------------------------
def quad_mesh(regions, lines, size):
    """gmsh 로 순수 사각형 메시. 점 사이마다 요소 2 개, 가운데 절점도 곡선 위.
    gmsh 4 는 준정렬 사각형(Algorithm 11), gmsh 5 는 그것이 없어져서 새 사각형 방식(Algorithm 9 + 재결합 3).
    regions [((Curve, 위치), [구멍 (Curve, 위치)])], lines [(영역 번호, (Curve, 위치))]"""
    import gmsh
    if gmsh.isInitialized():                       # 세션을 새로 열어야 매번 같은 결과가 나온다
        gmsh.finalize()
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setNumber("General.NumThreads", 1)
    gmsh.model.add("section")
    geo, tag, seg = gmsh.model.geo, {}, {}
    v5 = int(str(getattr(gmsh, "__version__", "4")).split(".")[0]) >= 5

    def point(p):
        key = (round(float(p[0]), 6), round(float(p[1]), 6))
        if key not in tag:
            tag[key] = geo.addPoint(*key, 0.0, size)
        return tag[key]

    def piece(cv, u, v):
        """절점 u ~ v 사이 : 거의 곧으면 직선, 아니면 스플라인"""
        a, b = cv.at(u), cv.at(v)
        ia, ib = point(a), point(b)
        if ia == ib:
            return None
        if (ib, ia) in seg:
            return -seg[(ib, ia)]
        if (ia, ib) not in seg:
            M, d = cv.at(np.linspace(u, v, 6)[1:-1]), b - a
            bow = np.abs(d[0] * (M[:, 1] - a[1]) - d[1] * (M[:, 0] - a[0])).max() / max(np.hypot(*d), 1e-9)
            seg[(ia, ib)] = geo.addLine(ia, ib) if bow < 0.01 else \
                geo.addSpline([ia] + [geo.addPoint(float(x), float(y), 0.0, size) for x, y in M] + [ib])
        return seg[(ia, ib)]

    def chain(cv, t):
        nxt = np.r_[t[1:], t[0] + cv.L] if cv.closed else t[1:]
        return [c for c in (piece(cv, u, v) for u, v in zip(t, nxt)) if c is not None]

    try:
        surf = [geo.addPlaneSurface([geo.addCurveLoop(chain(*q)) for q in [outer] + holes]) for outer, holes in regions]
        emb = {}
        for r, c in lines:
            emb.setdefault(r, set()).update(abs(x) for x in chain(*c))
        for t in {abs(x) for x in seg.values()}:
            geo.mesh.setTransfiniteCurve(t, 3 if v5 else 2)
        geo.synchronize()
        for r, ln in emb.items():
            gmsh.model.mesh.embed(1, sorted(ln), 2, surf[r])
        for name, v in (("Algorithm", 9 if v5 else 11), ("RecombineAll", 1), ("RecombinationAlgorithm", 3 if v5 else 1),
                        ("SubdivisionAlgorithm", 0),
                        ("MeshSizeMax", size), ("MeshSizeMin", 0.1 * size), ("MeshSizeFromCurvature", 0), ("Smoothing", 5)):
            gmsh.option.setNumber("Mesh." + name, v)
        gmsh.model.mesh.generate(2)
        nt, nc, _ = gmsh.model.mesh.getNodes()
        idx = np.full(int(nt.max()) + 1, -1, np.int64)
        idx[nt.astype(np.int64)] = np.arange(len(nt))
        free = np.zeros(len(nt), bool)
        free[idx[gmsh.model.mesh.getNodes(2, -1, False)[0].astype(np.int64)]] = True      # 윤곽선, 안내선 위가 아닌 절점
        types, _, nodes = gmsh.model.mesh.getElements(2)
        if any(gmsh.model.mesh.getElementProperties(t)[3] != 4 for t in types):
            raise RuntimeError("사각형이 아닌 요소가 남음")
        Q = np.vstack([idx[n.astype(np.int64)].reshape(-1, 4) for n in nodes])
        X = nc.reshape(-1, 3)[:, :2]
    finally:
        gmsh.model.remove()
        gmsh.finalize()
    used, inv = np.unique(Q, return_inverse=True)
    X, Q = X[used], inv.reshape(-1, 4)
    flip = np.array([poly_area(p) < 0 for p in X[Q]])
    Q[flip] = Q[flip][:, ::-1]
    return even_quads(X, Q, free[used]), Q


def even_quads(X, Q, free, iters=40):
    """안쪽 절점(free)만 옮겨 사각형을 고르게. 꼭짓점마다 (두 변 길이 제곱의 합) / (2 x 두 변이 만드는 넓이) 를 매겨
    (직각이고 두 변이 같으면 1, 찌그러질수록 커짐) 그 합이 가장 작은 자리를 뉴턴법으로 찾는다.
    gmsh 는 입력이 같아도 돌릴 때마다 좌표가 1e-5 mm 쯤 달라진다. 가장 작은 자리는 하나뿐이라 여기서 그 차이가 없어진다."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.linalg import splu
    C = np.concatenate([Q[:, [i, (i + 1) % 4, i - 1]] for i in range(4)])                       # 꼭짓점과 양옆 절점
    dof, n = np.stack([2 * C, 2 * C + 1], 2).reshape(-1, 6), 2 * len(X)
    I, J, fd = np.repeat(dof, 6, 1).ravel(), np.tile(dof, (1, 6)).ravel(), np.where(np.repeat(free, 2))[0]
    B = np.hstack([-np.vstack([np.eye(2)] * 2), np.eye(4)])                                     # 좌표 6 개 -> 두 변 u
    D = np.fliplr(np.diag([1.0, -1.0, -1.0, 1.0]))                                              # 넓이 d = u D u / 2

    def measure(X):
        u = X[dof] @ B.T
        d, s = 0.5 * ((u @ D) * u).sum(1), 0.5 * (u * u).sum(1)
        return u, d, s, float((s / d).sum()) if d.min() > 0 else np.inf

    x, near = X.ravel().copy(), False              # x : 좌표를 한 줄로 편 것
    u, d, s, e = measure(x)
    if not np.isfinite(e) or not len(fd):          # 뒤집힌 사각형이 있는 후보는 그대로 둔다 (벌점이 커서 뽑히지 않음)
        return X

    def moved(t):
        y = x.copy()
        y[fd] += t * p
        return y

    for _ in range(iters):
        v, d1, d2 = u @ D, d[:, None], d[:, None, None]
        g = (u / d1 - (s / d ** 2)[:, None] * v) @ B
        uv = u[:, :, None] * v[:, None]
        H = (np.eye(4) - (uv + uv.transpose(0, 2, 1)) / d2 - D * s[:, None, None] / d2
             + 2 * v[:, :, None] * v[:, None] * s[:, None, None] / d2 ** 2) / d2
        if not near:                               # 멀리 있을 때는 늘 내려가는 방향이 되도록 음의 곡률을 없앤다
            w, V = np.linalg.eigh(H)
            H = (V * np.maximum(w, 1e-9 * w[:, -1:])[:, None]) @ V.transpose(0, 2, 1)
        A = coo_matrix(((B.T @ H @ B).ravel(), (I, J)), (n, n)).tocsr()[fd][:, fd].tocsc()
        G = np.bincount(dof.ravel(), g.ravel(), n)[fd]
        p = -splu(A).solve(G)
        t = next((t for t in 0.5 ** np.arange(20) if measure(moved(t))[3] <= e + 1e-4 * t * (G @ p) + 1e-12 * e), 0.0)
        x, step = moved(t), t * np.abs(p).max()
        u, d, s, e = measure(x)
        if step < 1e-10:
            break
        near = step < 1e-3
    return np.round(x, 6).reshape(-1, 2)


def score_quads(X, Q):
    """단면의 벌점 (작을수록 반듯함) 과 요약. 불규칙 절점 : 안쪽은 요소 4 개, 경계는 각도 90 도마다 1 개가 정상"""
    val = np.bincount(Q.ravel(), minlength=len(X))
    e, c = np.unique(np.sort(np.concatenate([Q[:, [i, (i + 1) % 4]] for i in range(4)]), 1), axis=0, return_counts=True)
    bnd = np.zeros(len(X), bool)
    bnd[e[c == 1].ravel()] = True
    P = X[Q]
    ang, sj = np.zeros(Q.shape), np.zeros(Q.shape)
    for i in range(4):
        a, b = P[:, (i + 1) % 4] - P[:, i], P[:, i - 1] - P[:, i]
        cr = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]
        ang[:, i] = np.degrees(np.arctan2(cr, (a * b).sum(1))) % 360
        sj[:, i] = cr / np.maximum(np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1), 1e-12)
    total = np.bincount(Q.ravel(), ang.ravel(), len(X))
    dv = np.abs(val - np.where(bnd, np.maximum(np.round(total / 90.0), 1), 4)).astype(float)
    sj = sj.min(1)
    s = (dv[~bnd] ** 1.5).sum() + 0.7 * (dv[bnd] ** 1.5).sum() + 8.0 * np.maximum(0, 0.45 - sj).sum() + 20.0 * (sj <= 0.05).sum()
    return float(s), {"quads": len(Q), "irregular": int((dv[~bnd] > 0).sum()), "min_q": round(float(sj.min()), 3)}


def _try(loops, lines, rule, match, first):
    """후보 하나 : 점 놓기 -> 사각형"""
    curves = [Curve(P, f) for P, f in loops] + [Curve(L, closed=False) for L in lines]
    nl = len(loops)
    outer = [i for i in range(nl) if poly_area(loops[i][0]) > 0]
    hole = [i for i in range(nl) if i not in outer]
    own = {i: [j for j in hole if in_poly(loops[j][0][0], loops[i][0])] for i in outer}
    shape = [(loops[i][0], [loops[j][0] for j in own[i]]) for i in outer]
    big_first = lambda ix: sorted(ix, key=lambda i: -curves[i].L)
    groups = {"outer": big_first(outer), "hole": big_first(hole), "line": big_first(range(nl, len(curves)))}
    order = groups[first] + [i for k in ("outer", "hole", "line") if k != first for i in groups[k]]
    T = place_points(curves, order, rule, match, lambda p: in_material(p, shape) >= 0)
    c = lambda i: (curves[i], T[i])
    regs = [(c(i), [c(j) for j in own[i]]) for i in outer]
    ln = [(in_material(curves[i].at(0.5 * curves[i].L), shape), c(i)) for i in range(nl, len(curves))]
    return quad_mesh(regs, [q for q in ln if q[0] >= 0], 2.0 * rule[0])


def best_sections(regions, lines, h, density, centers, log=print, keep=3, sym_tol=0.15, round_deg=30.0, must=()):
    """여러 조건으로 나눠 보고 벌점이 낮은 순으로 keep 개. 결과 [{X, Q, score, info, mirror, ...}]
    lines : guide_lines 의 결과, density : 점 간격 = density * h (요소는 그 절반 크기)
    round_deg : 둥근 곳에서 요소 변 하나가 도는 각도의 한도. 줄이면 둥근 곳만 촘촘해진다
    must : 윤곽과 가까워도 잘라 내지 않는 안내선 (end_walls 의 결과)"""
    from scipy.spatial import cKDTree
    loops0 = [(np.asarray(Q, float), np.zeros(len(Q), bool)) for outer, holes in regions for Q in [outer] + holes]
    ctr, axes = max(((c, mirror_axes(regions, c, sym_tol * h)) for c in centers), key=lambda t: len(t[1]))
    edge = cKDTree(np.vstack([dense(P, True) for P, _ in loops0]))
    fine_edge = cKDTree(np.vstack([dense(P, True, 0.02) for P, _ in loops0]))
    total = sum(poly_area(P) for P, _ in loops0)

    def off_area(X, Q):
        """둥근 윤곽을 곧은 변으로 가로지르며 어긋난 넓이 (%)"""
        e, c = np.unique(np.sort(np.concatenate([Q[:, [i, (i + 1) % 4]] for i in range(4)]), 1), axis=0, return_counts=True)
        P = X[e[c == 1]]
        return 100.0 * float((np.linalg.norm(P[:, 1] - P[:, 0], axis=1) * fine_edge.query(P.mean(1))[0]).sum()) * 2 / 3 / total

    def domain(trim, axes):
        """안내선에서 윤곽과 가까운 곳을 잘라 내고 (너무 납작한 사각형이 생기므로), 대칭이면 반쪽만"""
        cut = [simplify(R, 0.012) for Ls, t in ((lines, trim), (must, 0.25)) for L in Ls
               for R in far_runs(dense(L), False, edge, t * h) if length(R) >= 1.2 * h]
        cur = (loops0, cut)
        for k in axes:
            cur = clip_half(*cur, k, ctr[k])
        return cur

    doms, found, fails, seen = {}, [], [], set()

    def run(f, match, first, trim, tol, nth=0):
        """조합 하나를 나눠 보고 벌점을 매긴다 (길이는 모두 h 의 배수).
        f : 점 간격 배율, match : 마주보는 선의 점을 맞추는 거리, first : 점을 먼저 놓을 선의 종류,
        trim : 윤곽과 이보다 가까운 안내선은 잘라 냄, tol : 요소 변이 곡선에서 벗어나도 되는 거리, nth : 같은 조합을 몇 번째로 다시 하는지"""
        key = (f, match, first, trim, tol, nth)
        if key in seen:
            return
        seen.add(key)
        try:
            if trim not in doms:
                doms[trim] = domain(trim, axes)
            big, r = density * h * f, round_deg / 30.0
            X, Q = _try(*doms[trim], (big, 0.3 * big * r, tol * h * r * r, round_deg), match, first)
            for k in reversed(axes):
                X, Q = unfold(X, Q, k, ctr[k])
            s, info = score_quads(X, Q)
            info["off_area_pct"] = round(off_area(X, Q), 2)
            s += 40.0 * info["off_area_pct"]
            found.append({"X": X, "Q": Q, "score": s, "info": info, "mirror": list(axes), "center": ctr, "key": key})
        except Exception as e:                     # 안 되는 조합은 버리고 다음 후보로
            fails.append(f"{type(e).__name__}: {e}")

    # 벌점이 같으면 사각형이 적은 것, 그것도 같으면 절점 좌표로 순서를 정해 늘 같은 것이 앞에 오게 한다
    best = lambda: sorted(found, key=lambda d: (round(d["score"], 2), len(d["Q"]), round(float((d["X"] ** 2).sum()), 2)))
    for axes in ([axes, axes[:1], axes[1:], []] if len(axes) == 2 else [axes, []]):
        doms.clear()
        seen.clear()
        for f in (1.0, 0.92, 1.08):
            for match in (1.3, 0.0):
                for first in ("outer", "line", "hole"):
                    run(f, match, first, 0.6, 0.03)
            run(f, 1.3, "outer", 0.6, 0.05)
        for f, match, first in [d["key"][:3] for d in best()[:2]]:
            for m, trim, tol in ((match, 0.3, 0.03), (match, 0.6, 0.05), (match, 0.3, 0.05), (0.9, 0.6, 0.03), (0.9, 0.6, 0.05)):
                run(f, m, first, trim, tol)
        for key in [d["key"][:5] for d in best()[:3]]:     # gmsh 는 같은 조합도 가끔 다르게 나누므로 앞선 것은 몇 번 더 해 본다
            for nth in (1, 2, 3):
                run(*key, nth)
        if found:
            break
    if not found:
        raise RuntimeError("단면을 사각형으로 나누지 못함: " + (fails[-1] if fails else "후보 없음"))
    out = []
    for d in best():                               # 똑같은 단면은 하나만
        if all(abs(d["score"] - e["score"]) > 1e-6 or d["info"] != e["info"] for e in out):
            out.append(d)
    b, mir = out[0], {0: "없음", 1: "반쪽", 2: "1/4"}[len(out[0]["mirror"])]
    log(f"단면 : 후보 {len(found)}개 중 선택 - 사각형 {b['info']['quads']}개, 불규칙 절점 {b['info']['irregular']}개, "
        f"윤곽과 어긋난 넓이 {b['info']['off_area_pct']} %, 벌점 {b['score']:.0f} (후보 최대 {max(d['score'] for d in found):.0f}), 대칭 {mir}")
    return out[:keep]
