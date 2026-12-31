# -*- coding: utf-8 -*-
"""
hex_relax.py : 자동 헥사 4 단계 - 찌그러지고 뒤집힌 요소를 한꺼번에 펴기

아래 에너지 하나를 줄이는 것으로 끝낸다 (형상당 10 초 ~ 2 분).

  에너지 = 요소가 '목표 상자'에서 찌그러진 정도   뒤집힌 요소는 값이 아주 커서 저절로 펴진다
         + 겉면이 CAD 에서 벗어난 정도            절점뿐 아니라 면 가운데와 변 가운데도 CAD 에 붙게
         + 처음 자리에서 벗어난 정도              끝면에서 먼 옆면은 처음부터 반듯하므로 그대로 두어 줄이 곧게 남게
         + 품질이 목표에 못 미치는 정도           [v30] 마지막 단계에서만. 가장 나쁜 요소를 골라서 끌어올린다

  목표 상자 : 요소마다 세 방향의 알맞은 길이. 나란한 변끼리 평균하므로 같은 층은 같은 두께가 된다
  겉면 절점 : 면 위에서는 미끄러지고, 모서리선 위에서는 선을 따라서만 움직이고, 꼭짓점은 고정
  푸는 방법 : L-BFGS (기울기로 푸는 준뉴턴법) 를 12~20 번씩 묶어 돌리고, 묶음마다 겉면을 CAD 에 다시 붙인다
  순서      : 전체 -> 아직 뒤집혀 있는 곳만 -> 전체 -> 품질이 목표에 못 미치는 곳만 세 번, 갈수록 세게 (relax)

[v30] 앞의 세 항은 '평균'을 좋게 만드는 식이라, 평균은 좋은데 몇백 개가 0.3~0.5 에 남아 있었다. 마지막 항은 요소 품질
(scaled Jacobian) 을 직접 보므로 그 몇백 개만 0.65 위로 올라오고, 이미 좋은 곳의 곧은 줄은 거의 그대로다.
"""
from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from core.hex_tools import CORNER_NB, HEX_EDGES, hex_sj

GOAL = 0.72                                    # 마지막 단계에서 요소마다 이 scaled Jacobian 은 넘기려고 한다
LIFT = (300.0, 1000.0, 1000.0)                 # 그때 끌어올리는 세기. 그래도 못 미친 요소는 단계마다 4 배씩 더 세게

# 방향(0, 1, 2)마다 나란한 변 4 개, 꼭짓점마다 이어진 세 변의 방향
PARALLEL = np.array([[(0, 1), (3, 2), (4, 5), (7, 6)], [(1, 2), (0, 3), (5, 6), (4, 7)], [(0, 4), (1, 5), (2, 6), (3, 7)]])
CORNER_DIR = np.array([[next(d for d in range(3) if any({k, j} == set(e) for e in PARALLEL[d].tolist())) for j in nb]
                       for k, nb in enumerate(CORNER_NB)])


def _corner_block(P, inv, eps, grad, goal=0.0, push=None):
    """요소 묶음의 찌그러짐 에너지와 기울기. P (3, 8, n) 좌표, inv (3, n) 목표 길이의 역수.
    꼭짓점마다 세 변을 목표 길이로 나눈 행렬 J 에서  mu = |J|^2 / (3 det^(2/3))  (정육면체 1, 찌그러질수록 큼).
    에너지 = mu^2 + 0.15 (1 + det^2) / det : 뒤쪽 항은 부피가 목표에서 너무 벗어나지 않게.
    det 이 0 이하인(뒤집힌) 꼭짓점이 있으면 det 대신 (det + sqrt(det^2 + eps^2)) / 2 를 써서 유한한 큰 값이 되게 한다.
    push (요소마다) 를 주면 scaled Jacobian 이 goal 보다 낮은 꼭짓점에 push * (goal - SJ)^2 를 더한다"""
    E, dmin = 0.0, np.inf
    G = np.zeros(P.shape) if grad else None
    for k, (a, b, c) in enumerate(CORNER_NB):
        i1, i2, i3 = inv[CORNER_DIR[k]]
        x0, y0, z0 = P[:, k]
        ax, ay, az = (P[0, a] - x0) * i1, (P[1, a] - y0) * i1, (P[2, a] - z0) * i1
        bx, by, bz = (P[0, b] - x0) * i2, (P[1, b] - y0) * i2, (P[2, b] - z0) * i2
        cx, cy, cz = (P[0, c] - x0) * i3, (P[1, c] - y0) * i3, (P[2, c] - z0) * i3
        ux, uy, uz = by * cz - bz * cy, bz * cx - bx * cz, bx * cy - by * cx
        D = ax * ux + ay * uy + az * uz
        dmin = min(dmin, float(D.min()))
        if eps > 0:
            r = np.sqrt(D * D + eps * eps)
            chi, dchi = 0.5 * (D + r), 0.5 * (1.0 + D / r)
        elif dmin <= 0:
            return np.inf, dmin, None
        else:
            chi, dchi = D, 1.0
        aa, bb, cc = ax * ax + ay * ay + az * az, bx * bx + by * by + bz * bz, cx * cx + cy * cy + cz * cz
        fr, t = aa + bb + cc, np.cbrt(chi)
        ic = 1.0 / (3.0 * t * t)
        mu, vol = fr * ic, 0.15 * (1.0 + D * D) / chi
        E += float((mu * mu + vol).sum())
        if push is not None:                       # 변을 목표 길이로 나눠도 scaled Jacobian 은 그대로다
            rn = 1.0 / np.sqrt(np.maximum(aa * bb * cc, 1e-300))
            sj = D * rn
            low = np.maximum(goal - sj, 0.0)
            E += float((push * low * low).sum())
        if not grad:
            continue
        q = 2.0 * mu
        cF = 2.0 * q * ic
        cD = (0.3 * D - vol * dchi - q * mu * (2.0 / 3.0) * dchi) / chi
        cA = cB = cC = cF
        if push is not None:
            s = 2.0 * push * low
            cD, cA, cB, cC = cD - s * rn, cF + s * sj / aa, cF + s * sj / bb, cF + s * sj / cc
        vx, vy, vz = cy * az - cz * ay, cz * ax - cx * az, cx * ay - cy * ax
        sx, sy, sz = ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx
        for d, (e1, e2, e3, n1, n2, n3) in enumerate(((ax, bx, cx, ux, vx, sx), (ay, by, cy, uy, vy, sy),
                                                      (az, bz, cz, uz, vz, sz))):
            g1, g2, g3 = (cA * e1 + cD * n1) * i1, (cB * e2 + cD * n2) * i2, (cC * e3 + cD * n3) * i3
            G[d, a] += g1
            G[d, b] += g2
            G[d, c] += g3
            G[d, k] -= g1 + g2 + g3
    return E, dmin, G


class Energy:
    """줄일 에너지 : 요소 모양 + CAD 에서 벗어난 정도 + 처음 자리에서 벗어난 정도"""

    def __init__(self, conn, N, terms=(), block=5000):
        from scipy.sparse import csr_matrix
        self.conn, self.CT, self.N, n = conn, conn.T.copy(), N, len(conn)
        self.blocks = [slice(a, min(a + block, n)) for a in range(0, n, block)]
        self.gather = csr_matrix((np.ones(8 * n), (self.CT.ravel(), np.arange(8 * n))), shape=(N, 8 * n))
        self.inv, self.eps, self.goal, self.push, self.terms = np.ones((3, n)), 0.0, 0.0, None, list(terms)
        self.pool = ThreadPoolExecutor(min(4, os.cpu_count() or 1))

    def _run(self, X, eps, grad):
        XT = np.ascontiguousarray(X.T)
        return list(self.pool.map(lambda s: _corner_block(XT[:, self.CT[:, s]], self.inv[:, s], eps, grad, self.goal,
                                                          None if self.push is None else self.push[s]), self.blocks))

    def min_det(self, X):
        return min(r[1] for r in self._run(X, 1.0, False))

    def __call__(self, X):
        R = self._run(X, self.eps, True)
        E = sum(r[0] for r in R)
        if not np.isfinite(E):
            return np.inf, None
        g = np.concatenate([r[2] for r in R], axis=2)
        G = np.stack([self.gather @ g[d].ravel() for d in range(3)], 1)
        for term in self.terms:
            e, gt = term(X)
            E += e
            G += gt
        return E, G


class OnCad:
    """겉면 사각형의 가운데와 (한 패치 안의) 변의 가운데가 CAD 면에 붙게 하는 용수철"""

    def __init__(self, bnd, N, k):
        from scipy.sparse import csr_matrix
        self.bnd, q = bnd, bnd.quads
        e = np.sort(np.concatenate([q[:, [k, (k + 1) % 4]] for k in range(4)]), 1)
        lab = np.tile(bnd.qlab, 4)
        o = np.lexsort((e[:, 1], e[:, 0]))
        e, lab = e[o], lab[o]
        s = np.nonzero((e[1:] == e[:-1]).all(1) & (lab[1:] == lab[:-1]))[0]
        n1, n2 = len(q), len(s)
        rows = np.r_[np.repeat(np.arange(n1), 4), np.repeat(np.arange(n1, n1 + n2), 2)]
        self.W = csr_matrix((np.r_[np.full(4 * n1, 0.25), np.full(2 * n2, 0.5)], (rows, np.r_[q.ravel(), e[s].ravel()])), shape=(n1 + n2, N))
        self.WT, self.lab, self.k = self.W.T.tocsr(), np.r_[bnd.qlab, lab[s]], k * np.r_[np.ones(n1), np.full(n2, 0.5)]

    def update(self, X):
        """지금 자리에서 가장 가까운 CAD 점과 법선"""
        self.y, _, t = self.bnd.SQ.closest(self.W @ X, k=6, patch=self.lab)
        self.n = self.bnd.SQ.nrm[t]

    def __call__(self, X):
        d = ((self.W @ X - self.y) * self.n).sum(1)
        return 0.5 * float((self.k * d * d).sum()), self.WT @ ((self.k * d)[:, None] * self.n)


class Spring:
    """절점을 정해 준 자리 T 에 세기 K (절점마다 세 방향) 로 약하게 묶어 두는 용수철"""

    def __init__(self, T, K):
        self.T, self.K = T, K

    def __call__(self, X):
        G = self.K * (X - self.T)
        return 0.5 * float((G * (X - self.T)).sum()), G


class TargetBox:
    """요소마다 목표 상자(세 방향 길이). 지금 길이를 나란한 변끼리, 이어지는 변끼리 여러 번 평균해서 고르게 만든다"""

    def __init__(self, conn, N):
        from scipy.sparse import csr_matrix
        n = len(conn)
        e = np.sort(conn[:, PARALLEL.reshape(12, 2)].reshape(-1, 2), 1)
        u, inv = np.unique(e[:, 0] * N + e[:, 1], return_inverse=True)
        inv = inv.reshape(-1)
        self.E, m = np.stack([u // N, u % N], 1), len(u)
        row = np.repeat(np.arange(3 * n), 4)
        self.mean = csr_matrix((np.full(12 * n, 0.25), (row, inv)), shape=(3 * n, m))              # 변 -> 요소 방향별 평균
        self.back = csr_matrix((1.0 / np.bincount(inv, minlength=m)[inv], (inv, row)), shape=(m, 3 * n))   # 다시 변으로
        # 이어지는 변 : 면 하나를 사이에 둔 두 요소에서 그 면에 수직인 변
        F = np.array([(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (3, 2, 6, 7), (1, 2, 6, 5), (0, 3, 7, 4)])
        f, o = conn[:, F].reshape(-1, 4), conn[:, F[[1, 0, 3, 2, 5, 4]]].reshape(-1, 4)
        s = np.argsort(f, 1)
        f, o = np.take_along_axis(f, s, 1), np.take_along_axis(o, s, 1)
        q = np.lexsort(f.T[::-1])
        f, o = f[q], o[q]
        s = np.nonzero((f[1:] == f[:-1]).all(1))[0]
        edge = lambda a, b: np.searchsorted(u, np.minimum(a, b) * N + np.maximum(a, b)).ravel()
        e1, e2 = edge(f[s], o[s]), edge(f[s + 1], o[s + 1])
        self.link = csr_matrix((np.ones(2 * len(e1)), (np.r_[e1, e2], np.r_[e2, e1])), shape=(m, m))
        self.n_link = np.asarray(self.link.sum(1)).ravel()

    def __call__(self, X, h, rounds=8, along=0.3, flat=4.0):
        L = np.linalg.norm(X[self.E[:, 0]] - X[self.E[:, 1]], axis=1)
        v, m = np.log(np.clip(L, 0.1 * h, 1.5 * h)), self.n_link > 0
        for _ in range(rounds):
            v = self.back @ (self.mean @ v)
            v[m] += along * ((self.link @ v)[m] / self.n_link[m] - v[m])
        B = np.exp((self.mean @ v).reshape(-1, 3))
        return np.maximum(B, B.max(1, keepdims=True) / flat).T              # 너무 납작한 목표는 두께를 조금 키움


class Slide:
    """겉면 절점이 움직일 수 있는 방향 : 면 -> 접평면, 모서리선 -> 접선, 꼭짓점 -> 고정, CAD 에서 떨어진 절점 -> 자유"""

    def __init__(self, bnd):
        self.bnd = bnd

    def update(self, X, off, fixed):
        b, c = self.bnd, np.where(fixed, 2, np.where(off, -1, self.bnd.cls))
        self.s, self.e, self.f = (np.nonzero(c == k)[0] for k in (0, 1, 2))
        self.n = b.SQ.nrm[b.SQ.closest(X[self.s], k=6, patch=b.l1[self.s])[2]]
        self.t = np.zeros((len(self.e), 3))
        key = b.ckey[self.e]
        for kk in np.unique(key):
            q = np.nonzero(key == kk)[0]
            tree, idx = b.CQ.trees[int(kk)]
            j = idx[tree.query(X[self.e[q]])[1]]
            d = b.CQ.B[j] - b.CQ.A[j]
            self.t[q] = d / np.maximum(np.linalg.norm(d, axis=1), 1e-12)[:, None]

    def __call__(self, G):
        G[self.s] -= (G[self.s] * self.n).sum(1)[:, None] * self.n
        G[self.e] = (G[self.e] * self.t).sum(1)[:, None] * self.t
        G[self.f] = 0.0
        return G


def _lbfgs(X, energy, slide, D, reach, iters, memory=7):
    """L-BFGS. D : 절점마다 알맞은 척도(길이^2), reach : 이 묶음에서 절점마다 움직일 수 있는 거리"""
    X0, (E, G) = X, energy(X)
    G, H, Dc = slide(G), [], D[:, None]
    for _ in range(iters):
        q, al = G.copy(), []
        for s, y, r in reversed(H):
            al.append(r * np.vdot(s, q))
            q -= al[-1] * y
        if H:
            s, y, r = H[-1]
            gam = 1.0 / (r * float((y * y * Dc).sum()))
        else:                                      # 첫 걸음 : 기울기가 큰 절점도 제 크기의 20 % 만 움직이게
            gn = np.sqrt((G * G).sum(1) * D)
            gam = 0.2 / max(float(np.percentile(gn[gn > 0], 98)), 1e-300) if (gn > 0).any() else 1.0
        d = q * (gam * Dc)
        for (s, y, r), a in zip(H, reversed(al)):
            d += (a - r * np.vdot(y, d)) * s
        d = -slide(d)
        n, lim = np.sqrt((d * d).sum(1)), 0.3 * reach
        big = n > lim
        d[big] *= (lim[big] / n[big])[:, None]
        slope = float(np.vdot(G, d))
        if slope >= 0:
            if not H:
                break
            H = []
            continue
        t, ok = 1.0, False
        for _ in range(10):                        # 에너지가 확실히 줄어드는 걸음만 받는다
            Xn = X + t * d
            mv = Xn - X0
            r = np.sqrt((mv * mv).sum(1))
            o = r > reach
            Xn[o] = X0[o] + mv[o] * (reach[o] / r[o])[:, None]
            En, Gn = energy(Xn)
            if np.isfinite(En) and En < E + 1e-4 * t * slope:
                ok = True
                break
            t *= 0.35
        if not ok:
            if not H:
                break
            H = []
            continue
        Gn = slide(Gn)
        s, y = Xn - X, Gn - G
        sy = float(np.vdot(s, y))
        if sy > 1e-12:
            H = (H + [(s, y, 1.0 / sy)])[-memory:]
        dE, X, E, G = E - En, Xn, En, Gn
        if dE < 1e-5 * abs(E):
            break
    return X, E


def _settle(X, moved, placed, conn, limit):
    """placed (CAD 에 붙인 자리) 로 옮긴다. 품질이 limit 아래로 떨어지는 요소의 절점은 붙이기 전 자리 moved 로,
    그래도 안 되면 옮기기 전 자리 X 로 되돌린다"""
    out, step = placed.copy(), np.zeros(len(X), np.int64)
    for _ in range(40):
        bad = conn[hex_sj(out, conn) < limit]
        if not len(bad):
            break
        low = step[bad].min(1)
        for k, back in ((0, moved), (1, X)):
            n = np.unique(bad[low == k])
            n = n[step[n] == k]
            out[n], step[n] = back[n], k + 1
        if (low >= 2).all():
            break
    return out


def _around(conn, elems, rings):
    """elems 와 그 둘레 rings 겹의 요소 (bool)"""
    for _ in range(rings):
        hit = np.zeros(int(conn.max()) + 1, bool)
        hit[conn[elems]] = True
        elems = hit[conn].any(1)
    return elems


def _solve(X, conn, bnd, h, inv, tie, loose, rounds, inner=12, part=None, pull=4.0, goal=0.0, push=None, floor=0.25,
           cad_weight=400.0, done=None):
    """에너지를 줄이는 묶음을 rounds 번. part (bool) 를 주면 그 요소들만 움직이고 나머지는 고정. 반환 X
    loose : CAD 에서 떨어져도 되는 절점, pull : 떨어진 절점을 CAD 로 당기는 세기
    goal, push : scaled Jacobian 이 goal 보다 낮은 꼭짓점을 push (숫자 하나 또는 요소마다) 의 세기로 끌어올림
    floor : 겉면을 CAD 에 붙이느라 품질이 이보다 나빠지는 것은 막음, done(sj) 가 참이면 일찍 끝냄"""
    whole, nodes, fixed = X, None, np.zeros(len(X), bool)
    if part is not None:                                   # 그 요소들만 떼어 작은 번호로
        nodes = np.unique(conn[part])
        local = np.full(len(X), -1, np.int64)
        local[nodes] = np.arange(len(nodes))
        fixed[conn[~part]] = True
        X, conn, bnd, inv, loose, fixed = X[nodes], local[conn[part]], bnd.part(nodes, local), inv[:, part], loose[nodes], fixed[nodes]
        push = push[part] if np.ndim(push) else push
        tie = [t[nodes] for t in tie]
    N, k = len(X), cad_weight / h ** 2
    cad, slide = OnCad(bnd, N, k), Slide(bnd)
    energy = Energy(conn, N)
    energy.inv, energy.goal, energy.push = inv, goal, None if push is None else np.broadcast_to(push, len(conn))
    E0 = np.unique(np.sort(conn[:, np.array(HEX_EDGES).ravel()].reshape(-1, 2), 1), axis=0)
    deg, on = np.maximum(np.bincount(E0.ravel(), minlength=N), 1), (bnd.cls >= 0) & ~fixed
    sj, place, last = hex_sj(X, conn), bnd.project(X), np.inf
    for _ in range(rounds):
        La = np.bincount(E0.ravel(), np.repeat(np.linalg.norm(X[E0[:, 0]] - X[E0[:, 1]], axis=1), 2), N) / deg
        off = on & (loose | (np.linalg.norm(X - place, axis=1) > 1e-3 * h))
        slide.update(X, off, fixed)
        cad.update(X)
        energy.terms = [cad, Spring(*tie), Spring(place, pull * k * off[:, None])]
        dm = energy.min_det(X)
        energy.eps = float(np.sqrt(1e-8 + 0.04 * min(0.0, dm) ** 2)) if dm <= 1e-4 else 0.0
        reach = 0.6 * np.maximum(La, 0.1 * h) * np.where(on, 0.7, 1.0)
        moved, E = _lbfgs(X, energy, slide, np.maximum(0.6 * La, 0.05 * h) ** 2, reach, inner)
        place = bnd.project(moved)
        X = _settle(X, moved, np.where((on & ~loose)[:, None], place, moved), conn,
                    np.where(sj > 0.05, np.minimum(sj, floor) - 1e-9, -2.0))
        sj, place = hex_sj(X, conn), bnd.project(X)
        if (done is not None and done(sj)) or (energy.eps == 0 and abs(last - E) < 5e-4 * E):
            break
        last = E if energy.eps == 0 else np.inf
    energy.pool.shutdown()
    if nodes is None:
        return X
    whole = whole.copy()
    whole[nodes] = X
    return whole


def relax(X, conn, bnd, h, hold=None, rounds=12, hold_weight=20.0, log=None):
    """찌그러진 메시 펴기 : 전체 -> 안 펴진 곳만 -> 전체 -> 품질이 낮은 곳만. 반환 (좌표, 요소별 scaled Jacobian)
    hold = (축, 처음 자리, 끝면에서 먼 정도 0~1) : 처음부터 반듯한 곳은 그 자리에 약하게 묶어 줄이 곧게 남게 한다.
    축 방향은 끝면에서 먼 곳만, 옆 방향은 겉면 절점만 묶는다"""
    N, t0, on, loose = len(X), time.time(), bnd.cls >= 0, np.zeros(len(X), bool)
    inv, tie = 1.0 / TargetBox(conn, N)(X, h), (X, np.zeros((N, 3)))
    if hold is not None:
        axis, first, far = hold
        q = np.full(N, np.inf)
        np.minimum.at(q, conn.ravel(), np.repeat(hex_sj(first, conn), 8))
        good = np.clip((q - 0.3) / 0.4, 0.0, 1.0)
        K = np.repeat((good * on)[:, None], 3, 1)
        K[:, axis] = good * far
        tie = first, K * hold_weight / h ** 2

    def say(what, X):
        sj = hex_sj(X, conn)
        if log:
            log(f"   {what}: 뒤집힌 요소 {int((sj <= 0).sum())}개, 최소 SJ {sj.min():.3f}, 평균 {sj.mean():.3f} ({time.time() - t0:.0f}s)")
        return sj

    run = lambda X, n, **k: _solve(X, conn, bnd, h, inv, tie, loose, n, **k)
    say(f"요소 {len(conn)}개 펴기 전", X)
    X = run(X, 4)
    sj = say("전체 펴기 1", X)
    # 안 펴진 곳만 따로 : 그대로 -> 모서리선에서 풀고 -> CAD 면에서 조금 떨어지는 것까지 허용
    for stage in range(3):
        hard = sj <= 0.05
        if not hard.any():
            break
        n = np.unique(conn[_around(conn, hard, 1)])
        if stage == 1:
            bnd.release(n[on[n]])
        elif stage == 2:
            loose[n[on[n]]] = True
        X = run(X, 14, inner=20, part=_around(conn, hard, 4), done=lambda s: s.min() > 0.05)
        sj = say(("막힌 곳만", "막힌 곳 : 모서리선에서 풀고", "막힌 곳 : CAD 면에서도 풀고")[stage], X)
    X = run(X, rounds - 4)
    sj = say("전체 펴기 2", X)
    if loose.any() and sj.min() > 0:                       # 풀어 준 절점을 점점 세게 당겨 다시 CAD 로
        part = _around(conn, np.isin(conn, np.nonzero(loose)[0]).any(1), 2)
        for pull in (4.0, 16.0, 64.0):
            X = run(X, 3, inner=20, part=part, pull=pull, goal=0.5, push=100.0)
        n = np.nonzero(loose)[0]
        X = _settle(X, X, bnd.project(X, n), conn, np.minimum(hex_sj(X, conn), 0.2) - 1e-9)
        loose[n[np.linalg.norm(X[n] - bnd.project(X, n)[n], axis=1) < 1e-6]] = False
        sj = say(f"CAD 로 되돌림 (못 붙은 절점 {int(loose.sum())}개)", X)
    # 품질 끌어올리기 : 목표에 못 미치는 요소와 그 둘레만 풀고, 그래도 남은 요소는 점점 더 세게
    gain = np.ones(len(conn))
    for k, push in enumerate(LIFT):
        X = _settle(X, X, bnd.project(X), conn, np.minimum(sj, 0.25) - 1e-9)           # 남은 절점을 CAD 에 마저 붙이고
        sj, off = hex_sj(X, conn), np.linalg.norm(X - bnd.project(X), axis=1) > 0.02
        weak = (sj < GOAL) | off[conn].any(1)
        if not weak.any() or sj.min() <= 0:
            break
        gain[weak] *= 4.0 if k else 1.0
        X = run(X, 6, inner=20, part=_around(conn, weak, 2), pull=16.0, floor=0.6, goal=GOAL, push=push * gain)
        sj = say(f"나쁜 요소 끌어올리기 {k + 1} (대상 {int(weak.sum())}개)", X)
    Xp = bnd.project(X)
    X = _settle(X, X, Xp, conn, np.minimum(sj, 0.25) - 1e-9)
    d = np.linalg.norm(X - Xp, axis=1)
    if log and d.max() > 0.02:
        log(f"   CAD 면에 다 붙지 못한 절점 {int((d > 0.02).sum())}개, 거리 최대 {d.max():.3f} mm")
    return X, hex_sj(X, conn)
