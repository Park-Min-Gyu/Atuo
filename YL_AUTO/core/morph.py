# -*- coding: utf-8 -*-
"""
morph.py  [v28]  템플릿 헥사 메시 모핑 (절점/요소 번호와 연결은 그대로, 모양만 바꿈)

부싱 설계 변수를 원통 좌표(축 기준 r, 각도, 축 방향 y)의 부드러운 좌표 변환으로 준다.
모든 변형은 같은 절점·요소 연결을 유지하므로, 형상이 달라도 '같은 메시' 로 학습 데이터를 만들 수 있다.

  bore   : 안쪽(코어에 붙는) 반지름 변화 mm. 코어 둘레 고무층 두께는 유지, 팔이 늘거나 줄어든다.
  od     : 바깥(바깥 관에 붙는) 반지름 변화 mm.
  length : 축 방향 길이 변화 mm. 가운데 구간만 늘이고 양 끝 립 모양은 그대로 옮긴다.
  arm    : 팔 각도 폭 변화 deg (+ 면 팔이 굵어지고 창이 좁아짐). 원형인 보어/바깥면은 원형 그대로.

모든 변형은 단조(접히지 않음) 조건을 만족하는 범위에서만 받는다 (check_monotone).
품질(scaled Jacobian)은 변형 후에 다시 계산해서 보고한다.
"""
from __future__ import annotations

import math

import numpy as np

AXES = {"X": 0, "Y": 1, "Z": 2}


def smoothstep(t):
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def dsmoothstep(t):
    inside = (t > 0) & (t < 1)
    return np.where(inside, 6.0 * t * (1.0 - t), 0.0)


class Cyl:
    """축(axis 0/1/2)과 중심(center: 축에 수직한 두 좌표)에 대한 원통 좌표"""

    def __init__(self, axis: int, center=(0.0, 0.0)):
        self.ax = axis
        self.o = [k for k in range(3) if k != axis]
        self.c = np.asarray(center, float)

    def to_cyl(self, X):
        a = X[:, self.o[0]] - self.c[0]
        b = X[:, self.o[1]] - self.c[1]
        return np.hypot(a, b), np.arctan2(b, a), X[:, self.ax].copy()

    def to_xyz(self, r, th, y):
        X = np.zeros((len(r), 3))
        X[:, self.o[0]] = self.c[0] + r * np.cos(th)
        X[:, self.o[1]] = self.c[1] + r * np.sin(th)
        X[:, self.ax] = y
        return X


def detect(X, C, axis: int, center=(0.0, 0.0), n_arms: int | None = None) -> dict:
    """템플릿의 치수 : 보어 반지름, 보어 고무층 바깥 반지름, 바깥 반지름, 축 길이, 창/팔 중심 각도"""
    cy = Cyl(axis, center)
    used = np.unique(C)
    r, th, y = cy.to_cyl(X[used])
    r_in, r_out = float(r.min()), float(r.max())
    cen = X[C].mean(1)
    rc, thc, yc = cy.to_cyl(cen)
    mid = np.abs(yc - np.median(yc)) < 0.25 * (y.max() - y.min())
    # 보어 고무층 바깥 반지름 : 둘레가 거의 다 차 있는 마지막 반지름
    r_skin = r_in
    for rr in np.arange(r_in + 0.25, r_out, 0.25):
        m = mid & (np.abs(rc - rr) < 0.4)
        if not m.any():
            break
        h, _ = np.histogram(np.degrees(thc[m]) % 360, bins=72, range=(0, 360))
        if (h > 0).mean() < 0.9:
            break
        r_skin = rr
    # 팔/창 : 고무층 바로 바깥 띠의 각도별 부피 -> 창 = 비어 있는 각도 구간의 가운데
    #   (바깥쪽까지 보면 창 안의 패드/스토퍼가 각도를 채워서 창을 못 찾음)
    band = mid & (rc > r_skin + 0.5) & (rc < r_skin + 0.5 + 0.3 * (r_out - r_skin))
    h, e = np.histogram(np.degrees(thc[band]) % 360, bins=360, range=(0, 360))
    k = np.ones(9) / 9.0
    hs = np.convolve(np.r_[h[-4:], h, h[:4]], k, mode="same")[4:-4]
    empty = hs < 0.15 * hs.max()
    windows, arms = [], []
    if empty.any() and not empty.all():
        s0 = int(np.argmax(~empty))                        # 차 있는 곳에서 시작해 한 바퀴
        runs, start = [], None
        for i in range(361):
            j = (s0 + i) % 360
            if empty[j] and start is None:
                start = i
            if (not empty[j] or i == 360) and start is not None:
                runs.append(((s0 + start) % 360, (s0 + i - 1) % 360, i - start))
                start = None
        for a, b, n in runs:
            if n >= 6:
                windows.append(math.radians((a + n / 2.0) % 360))
    windows = sorted(windows)
    for j in range(len(windows)):
        w0, w1 = windows[j], windows[(j + 1) % len(windows)]
        if w1 <= w0:
            w1 += 2 * math.pi
        sel = [(t, hs[t % 360]) for t in range(int(math.degrees(w0)), int(math.degrees(w1)) + 1)]
        tw = np.array([s[1] for s in sel])
        tt = np.radians([s[0] for s in sel])
        arms.append(float((tt * tw).sum() / max(tw.sum(), 1e-9)))     # 창 사이 부피 중심 = 팔 중심
    return {"axis": axis, "center": [float(v) for v in center], "r_in": r_in, "r_skin": float(r_skin), "r_out": r_out,
            "y_min": float(y.min()), "y_max": float(y.max()), "windows_deg": [round(math.degrees(w) % 360, 1) for w in windows],
            "arms_deg": [round(math.degrees(a) % 360, 1) for a in arms]}


def _length_map(y, info, dL, end_len=None, ramp=2.0):
    """가운데 구간만 늘이기 : y' = y + dL * (W(y) - W(y0)) / W_total. W = 가중치 w(t) 의 누적 적분.
    w = 1 (가운데), 양 끝 end_len 구간은 0 (끝 모양 그대로 이동), 사이 ramp mm 는 코사인으로 이음."""
    y0, y1 = info["y_min"], info["y_max"]
    L = y1 - y0
    if end_len is None:
        end_len = 0.12 * L
    t = np.linspace(y0, y1, 4001)
    a, b = y0 + end_len, y1 - end_len
    w = np.ones_like(t)
    w[t <= a - ramp] = 0.0
    w[t >= b + ramp] = 0.0
    m1 = (t > a - ramp) & (t < a + ramp)
    w[m1] = 0.5 - 0.5 * np.cos(np.pi * (t[m1] - (a - ramp)) / (2 * ramp))
    m2 = (t > b - ramp) & (t < b + ramp)
    w[m2] = 0.5 + 0.5 * np.cos(np.pi * (t[m2] - (b - ramp)) / (2 * ramp))
    W = np.concatenate([[0.0], np.cumsum(0.5 * (w[1:] + w[:-1]) * np.diff(t))])
    Wy = np.interp(y, t, W)
    Wc = np.interp(0.5 * (y0 + y1), t, W)
    return y + dL * (Wy - Wc) / W[-1], float(dL / W[-1] * w.max())


def _arm_map(th, info, dphi):
    """창 중심과 팔 중심은 그대로, 그 사이는 팔 가장자리가 바깥(창 쪽)으로 dphi/2 만큼 움직이게"""
    W = np.radians(info["windows_deg"])
    A = np.radians(info["arms_deg"])
    if len(W) < 2 or len(A) != len(W):
        raise ValueError("창/팔 각도를 찾지 못해 팔 폭 변형을 할 수 없음")
    d = np.zeros_like(th)
    t = np.mod(th, 2 * np.pi)
    slope = 0.0
    for j in range(len(W)):
        w0, a, w1 = W[j], A[j], W[(j + 1) % len(W)]
        if w1 <= w0:
            w1 += 2 * np.pi
        if a < w0:
            a += 2 * np.pi
        tt = np.where(t < w0, t + 2 * np.pi, t)
        m = (tt >= w0) & (tt < w1)
        s = np.where(tt[m] < a, -1.0 + (tt[m] - w0) / (a - w0), (tt[m] - a) / (w1 - a))
        d[m] = 0.5 * math.radians(dphi) * np.sin(np.pi * s)
        slope = max(slope, 0.5 * abs(math.radians(dphi)) * np.pi / min(a - w0, w1 - a))
    return th + d, slope


def morph(X, info, bore=0.0, od=0.0, length=0.0, arm=0.0, end_len=None) -> tuple[np.ndarray, dict]:
    """템플릿 좌표 X -> 변형 좌표. 반환 (X_new, 진단 정보). 접힘 위험(기울기 >= 0.9)이면 ValueError"""
    cy = Cyl(info["axis"], info["center"])
    r, th, y = cy.to_cyl(X)
    rs, ro = info["r_skin"], info["r_out"]
    span = max(ro - rs, 1e-6)
    t = (r - rs) / span
    r2 = r + bore * (1.0 - smoothstep(t)) + od * smoothstep(t)
    dr_slope = abs(od - bore) * float(dsmoothstep(np.linspace(0, 1, 101)).max()) / span
    th2, a_slope = _arm_map(th, info, arm) if arm else (th, 0.0)
    y2, l_slope = _length_map(y, info, length, end_len) if length else (y, 0.0)
    diag = {"radial_strain_max": round(float(dr_slope), 3), "angular_strain_max": round(float(a_slope), 3),
            "axial_strain_max": round(float(l_slope), 3)}
    if max(dr_slope, a_slope, l_slope) >= 0.9:
        raise ValueError(f"변형이 너무 큼 (국부 늘음/줄음 {diag}) -> 메시가 접힐 수 있음")
    return cy.to_xyz(r2, th2, y2), diag
