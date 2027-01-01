"""Branches in front of a subject. Vision's subject matte takes a branch that crosses in front of a bird with the bird,
so lifting the bird lifts a stripe of branch. bands() finds such branches and leaves them out of the matte.

What it looks for is a band that goes in at one side of the outline and out at the other: at both places the outline has
no edge in the picture (the band's colour runs on across it), outside the outline the band carries on with two clear
sides, and between the two places it is one smooth line of one width, at most a quarter as wide as it is long. The line
and the width are fitted where the band is seen best and bridged across the subject. A band that is too soft to tell
from the plumage under it, or that bends away right where it leaves the subject, is not found; a perch behind a subject
of its own colour would be, which is why a mask asks for this (`twigs` in its recipe) and it is never on by itself.
Measured on the night heron _DSC9128 and against the other 23 photos of verify-24 (nothing taken from them)."""
import numpy as np
from PIL import Image, ImageFilter

VERSION = 'twigs/1'
D = 8           # how far each side of the outline the picture is compared, in pixels of the patch
OPEN = .07      # the outline is open where the two sides differ by less than this (sRGB values, 0 to 1)
TOL = .10       # a pixel is of the band when it is this close to the band's colour outside the subject...
SOFT = .30      # ...or, where a band out of focus lets the subject through, half way to what lies beside it, up to this
REACH = 40      # how far past the outline the band must carry on


def bands(A, M):
    """A: the picture, h x w x 3 floats 0 to 1 (sRGB values); M: the matte over the same part, h x w floats 0 to 1.
    Returns h x w floats: 1 on a band that crosses in front of the matte, soft at its sides."""
    h, w = M.shape; blur = lambda a, s: np.asarray(Image.fromarray(a).filter(ImageFilter.GaussianBlur(s)))
    A = np.dstack([blur((A[..., c] * 255).astype(np.uint8), 1.5) for c in range(3)]).astype(np.float32) / 255
    gy, gx = np.gradient(blur((M * 255).astype(np.uint8), 3).astype(np.float32)); n = np.hypot(gx, gy) + 1e-6; nx, ny = -gx / n, -gy / n     # pointing out
    inn = M > .5; edge = inn & ~(np.roll(inn, 1, 0) & np.roll(inn, -1, 0) & np.roll(inn, 1, 1) & np.roll(inn, -1, 1)); edge[[0, -1]] = False; edge[:, [0, -1]] = False
    at = lambda x, y: A[np.clip(np.rint(y).astype(int), 0, h - 1), np.clip(np.rint(x).astype(int), 0, w - 1)]
    ys, xs = np.where(edge); outc = at(xs + D * nx[ys, xs], ys + D * ny[ys, xs]); op = np.linalg.norm(outc - at(xs - D * nx[ys, xs], ys - D * ny[ys, xs]), axis=1) < OPEN
    # the open stretches of the outline: runs of open outline pixels, gaps of 2 px closed; the 12 longest
    todo = np.zeros((h, w), bool); todo[ys[op], xs[op]] = True; idx = {(x, y): k for k, (x, y) in enumerate(zip(xs.tolist(), ys.tolist()))}; segs = []
    for x, y in zip(xs[op].tolist(), ys[op].tolist()):
        if not todo[y, x]: continue
        todo[y, x] = False; stack, got = [(x, y)], []
        while stack:
            px, py = stack.pop(); got.append(idx[(px, py)])
            for qx in range(max(px - 2, 0), min(px + 3, w)):
                for qy in range(max(py - 2, 0), min(py + 3, h)):
                    if todo[qy, qx]: todo[qy, qx] = False; stack.append((qx, qy))
        if len(got) >= 6: segs.append(np.array(got))
    S = [(np.array([xs[s].mean(), ys[s].mean()]), outc[s].mean(0)) for s in sorted(segs, key=len, reverse=True)[:12]]
    out = np.zeros((h, w), np.uint8)
    for i in range(len(S)):
        for j in range(i + 1, len(S)):
            (ca, cola), (cb, colb) = S[i], S[j]; v = cb - ca; L = float(np.hypot(*v))
            if L < 40 or np.linalg.norm(cola - colb) > TOL: continue
            u = v / L; p = np.array([-u[1], u[0]]); R = int(max(16, min(.35 * L, 90))); T = np.arange(-REACH, L + REACH + 1, 2.0); off = np.arange(-R, R + 1); nT = len(T)
            X = ca[0] + T[:, None] * u[0] + off[None] * p[0]; Y = ca[1] + T[:, None] * u[1] + off[None] * p[1]; seen = (X >= 0) & (X < w) & (Y >= 0) & (Y < h)
            d = np.where(seen, np.linalg.norm(at(X, Y) - (cola[None] + np.clip(T / L, 0, 1)[:, None] * (colb - cola)[None])[:, None], axis=2), 9)
            lo, hi, good = np.full(nT, np.nan), np.full(nT, np.nan), np.zeros(nT, bool); t0 = REACH // 4
            for order in (range(t0, nT), range(t0 - 1, -1, -1)):          # follow the band from where it goes in, both ways
                c = R
                for t in order:
                    row = d[t]; k0 = max(c - 6, 0); c = k0 + int(np.argmin(row[k0:c + 7])); far = np.median(row[row < 9]) if (row < 9).any() else 9
                    thr = min(max(TOL, .5 * (row[c] + far)), SOFT)
                    if row[c] > thr or far - row[c] < .06: continue
                    l = r = c
                    while l > 0 and row[l - 1] < thr: l -= 1
                    while r < 2 * R and row[r + 1] < thr: r += 1
                    if l > 0 and r < 2 * R: lo[t], hi[t], good[t] = l, r, True; c = (l + r) // 2          # two sides: something else lies beside it
            inside = (T >= 0) & (T <= L); before, after = T < -6, T > L + 6
            if good.sum() < 12 or (good & ~inside).sum() < 6: continue
            mid, wd = (lo + hi) / 2, hi - lo; wm = float(np.nanmedian(wd[good & ~inside])); tt = np.arange(nT); wide = good & (np.abs(wd - wm) < .6 * wm + 3); fit = wide
            for _ in range(3):                          # one smooth line of one width: what strays from it is something else of its colour
                if fit.sum() < 8: break
                line = np.polyval(np.polyfit(tt[fit], mid[fit], 2), tt); fit = wide & (np.abs(mid - line) < .3 * wm + 2)
            else:
                on = M[np.clip(np.rint(ca[1] + T[inside] * u[1]).astype(int), 0, h - 1), np.clip(np.rint(ca[0] + T[inside] * u[0]).astype(int), 0, w - 1)] > .5
                if min(fit[before].mean(), fit[after].mean()) < .6 or fit[inside].mean() < .4 or on.mean() < .7 or wm > .25 * L: continue
                sel = (np.abs(off[None] - (line[:, None] - R)) <= wm / 2 + 2) & seen
                out[np.rint(Y[sel]).astype(int), np.rint(X[sel]).astype(int)] = 255
    return np.asarray(Image.fromarray(out).filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(2.5))).astype(np.float32) / 255


def netpbm(f):
    """a binary PGM or PPM (8 bit) as an array"""
    b = f.read_bytes(); kind, w, h, _ = b.split(None, 4)[:4]; n = 3 if kind == b'P6' else 1; px = np.frombuffer(b[len(b) - int(w) * int(h) * n:], np.uint8)
    return px.reshape(int(h), int(w), 3) if n == 3 else px.reshape(int(h), int(w))


def leave_out(matte, picture):
    """take the bands in front out of the matte file (PGM), given the picture over the same part (PPM, filmlab-matte --picture);
    returns the share of the matte that was taken"""
    M = netpbm(matte).astype(np.float32) / 255; B = bands(netpbm(picture).astype(np.float32) / 255, M); new = M * (1 - B)
    if B.max() > 0: matte.write_bytes(b'P5\n%d %d\n255\n' % (M.shape[1], M.shape[0]) + np.rint(new * 255).astype(np.uint8).tobytes())
    return round(float(1 - new.sum() / max(M.sum(), 1e-9)), 4)
