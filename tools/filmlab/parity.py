"""parity: the same chart through solbe-film (the Swift/Metal port filmlab uses) and through upstream Python
spektrafilm, per stock, with the patch differences as CIEDE2000.

It measures how faithful the port is to its reference, not how close either is to real film.

  <python3.13 with spektrafilm's core deps> parity.py --upstream <spektrafilm checkout at v0.3.3> [--out DIR] [stock ...]

Both sides get the same pixels: the chart is decoded once by solbe-film (--no-film --float, linear Display P3) and
that file is what Python reads. Grain, spatial effects and auto exposure are off on both sides. Negatives are printed
on --paper; positives are scanned with the drum scanner (filmlab's default).

Found 2027-01-01 against v0.3.3: every negative agrees on the print route (mean dE 0.06). The four positives do
not (mean 1.6 to 2.6 with the drum scanner). Two causes, both still open: the film is exposed 0.08 log10 (0.27 stop)
less than upstream, the same on every patch (tap log_e_film; negatives have no offset), and the scanner models (an
unmixing matrix per scanner) are SOLBE's own with nothing upstream to compare to. So positives fail here until the
exposure offset is explained or fixed.

Setting up (the GUI packages are not needed):
  git -C <spektrafilm> worktree add --detach <dir>/spk033 v0.3.3
  uv venv -p 3.13 <dir>/pyenv && uv pip install -p <dir>/pyenv/bin/python numpy scipy colour-science scikit-image \
      matplotlib opt-einsum numba OpenImageIO pyfftw rawpy exiv2 lensfunpy
"""
import argparse, subprocess, sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
BIN = HERE.parents[1] / 'ios/Packages/SpektrafilmCore/.build/release/solbe-film'
N, COLS = 48, 8           # patch size in pixels, patches per row
OK = 2.0                  # mean dE2000 under this: the port agrees with its reference (about what a trained eye can see side by side)


def chart():
    """24 ColorChecker patches and a 16-step gray ramp (one stop apart around mid gray, up to white), linear sRGB"""
    import colour
    cc = colour.CCS_COLOURCHECKERS['ColorChecker 2005']
    rgb = [colour.XYZ_to_sRGB(colour.xyY_to_XYZ(xyY), cc.illuminant, apply_cctf_encoding=False) for xyY in cc.data.values()]
    ramp = [[min(0.184 * 2 ** (s / 2), 1.0)] * 3 for s in range(-11, 5)]
    patches = np.clip(np.array(rgb + ramp), 0, 1)
    names = list(cc.data) + [f'gray {s / 2:+.1f}EV' for s in range(-11, 5)]
    rows = -(-len(patches) // COLS)
    img = np.zeros((rows * N, COLS * N, 3))
    for i, p in enumerate(patches): img[i // COLS * N:(i // COLS + 1) * N, i % COLS * N:(i % COLS + 1) * N] = p
    return img, names


def patch_means(img, n):
    return np.array([img[i // COLS * N + 8:(i // COLS + 1) * N - 8, i % COLS * N + 8:(i % COLS + 1) * N - 8, :3].reshape(-1, 3).mean(0) for i in range(n)])


def read(path):
    import OpenImageIO as oiio
    a = oiio.ImageInput.open(str(path)); s = a.spec(); px = a.read_image('float'); a.close()
    return np.asarray(px).reshape(s.height, s.width, s.nchannels)[..., :3].astype(np.float64)


def write(path, img):
    import OpenImageIO as oiio
    a = np.clip(img, 0, 1).astype(np.float32); o = oiio.ImageOutput.create(str(path))
    o.open(str(path), oiio.ImageSpec(a.shape[1], a.shape[0], 3, 'uint16')); o.write_image(a); o.close()


def swift(src, out, film, paper, positive, extra=()):
    route = ['--scan', '--scanner', 'drum'] if positive else ['--print', paper]
    r = subprocess.run([str(BIN), str(src), '-o', str(out), '--film', film, *route, '--no-auto-exposure', '--no-grain', '--no-spatial',
                        '--no-adaptation-surface', *extra], capture_output=True, text=True)
    if r.returncode: sys.exit(f'solbe-film {film}: {r.stderr.strip() or r.stdout.strip()}')


def python(linear_p3, film, paper, positive):
    from spektrafilm import init_params, simulate
    p = init_params(film_profile=film, print_profile=paper)
    p.io.input_color_space, p.io.input_cctf_decoding = 'Display P3', False
    p.io.output_color_space, p.io.output_cctf_encoding = 'sRGB', True
    p.io.scan_film = positive
    p.camera.auto_exposure = False
    p.debug.deactivate_spatial_effects = p.debug.deactivate_stochastic_effects = True
    return np.asarray(simulate(linear_p3, p))


def delta_e(a, b):
    import colour
    lab = lambda x: colour.XYZ_to_Lab(colour.sRGB_to_XYZ(np.clip(x, 0, 1)))
    return colour.delta_E(lab(a), lab(b), method='CIE 2000')


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('stocks', nargs='*'); ap.add_argument('--upstream', required=True); ap.add_argument('--out', default='parity-out')
    ap.add_argument('--paper', default='kodak_portra_endura', help="paper for negatives (filmlab's default for still stocks)")
    a = ap.parse_args()
    sys.path.insert(0, str(Path(a.upstream) / 'src'))
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)

    films = {}
    for line in subprocess.run([str(BIN), '--list'], capture_output=True, text=True, check=True).stdout.splitlines():
        p = line.strip().split('\t')
        if len(p) == 3: films[p[0]] = (p[1], p[2] == 'positive')
    stocks = a.stocks or list(films)
    if bad := [s for s in stocks if s not in films]: sys.exit(f'unknown stock: {bad}; see solbe-film --list')

    img, names = chart()
    import colour
    write(out / 'chart.png', colour.cctf_encoding(img, function='sRGB'))
    swift(out / 'chart.png', out / 'chart-linear-p3.tiff', 'kodak_portra_400', a.paper, False, ['--no-film', '--float'])
    lin = read(out / 'chart-linear-p3.tiff')
    back = colour.RGB_to_RGB(patch_means(lin, len(names)), 'Display P3', 'sRGB')       # the decode must give the chart back, or nothing below means anything
    assert np.abs(back - patch_means(img, len(names))).max() < 0.004, f'solbe-film decoded the chart differently: {np.abs(back - patch_means(img, len(names))).max():.4f}'

    rows, sheet = [], []
    for s in stocks:
        name, positive = films[s]
        swift(out / 'chart.png', out / f'{s}.swift.png', s, a.paper, positive)
        sw, py = read(out / f'{s}.swift.png'), python(lin, s, a.paper, positive)
        write(out / f'{s}.python.png', py)
        de = delta_e(patch_means(sw, len(names)), patch_means(py, len(names)))
        rows.append((s, name, 'scan' if positive else 'print', de))
        sheet.append(np.concatenate([sw, np.ones((sw.shape[0], 6, 3)), py], axis=1))
        worst = int(de.argmax())
        print(f'{s:26} {rows[-1][2]:5}  mean {de.mean():5.2f}  p95 {np.percentile(de, 95):5.2f}  max {de.max():5.2f} ({names[worst]})  {"ok" if de.mean() < OK else "DIFFERS"}', flush=True)
    bad = [s for s, _, route, de in rows if de.mean() >= OK]
    write(out / 'sheet.png', np.concatenate(sheet, axis=0))       # one stock per band: Swift left, Python right
    with open(out / 'parity.tsv', 'w') as f:
        f.write('stock\troute\t' + '\t'.join(names) + '\n')
        for s, _, route, de in rows: f.write(f'{s}\t{route}\t' + '\t'.join(f'{x:.2f}' for x in de) + '\n')
    print(f'{out}/sheet.png (Swift | Python per stock), {out}/parity.tsv (dE2000 per patch)')
    if bad: sys.exit(f'the port differs from upstream: {bad}')


if __name__ == '__main__':
    main()
