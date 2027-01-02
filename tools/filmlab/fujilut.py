"""fujilut: Fujifilm's own Film Simulation LUTs (PROVIA, Velvia, CLASSIC CHROME, CLASSIC Neg., REALA ACE ...) on a photo.

The LUTs are Fujifilm's free F-Log2 3D LUTs (https://www.fujifilm-x.com/support/download/lut/, the GFX ETERNA 55 pack
has ten simulations). They expect F-Log2 in F-Gamut and give a finished BT.709 picture, so the photo goes:
  solbe-film --no-film --float (linear Display P3, highlights kept) -> F-Gamut -> F-Log2 -> LUT -> 16-bit PNG.
The LUT files are Fujifilm's and are not in this repository: point --luts at the unzipped F-Log2 folder.

  <python3.13 with colour-science, OpenImageIO, Pillow> fujilut.py photo.ARW --luts <.../65Grid/F-Log2> [--out DIR] [--ev 0.3] [--long-edge 1600] [sim ...]
  fujilut.py --selftest --luts <...>      the neutral LUT must give a gray ramp back as a gray ramp

With no sim named, every LUT in the folder is rendered and a labelled sheet.jpg is written beside them.
"""
import argparse, re, subprocess, sys
from pathlib import Path

import numpy as np
import colour

HERE = Path(__file__).resolve().parent
BIN = HERE.parents[1] / 'ios/Packages/SpektrafilmCore/.build/release/solbe-film'


def luts(folder):
    """{'CLASSIC-CHROME': path}; the two neutral ones (WDR-709, FLog2-709) come last"""
    found = {re.sub(r'^FLog2_to_|_\d+grid.*$', '', p.name): p for p in sorted(Path(folder).glob('FLog2_to_*.cube'))}
    if not found: sys.exit(f'no FLog2_to_*.cube in {folder}')
    return dict(sorted(found.items(), key=lambda kv: (kv[0].endswith('709'), kv[0])))


def develop(linear_p3, lut):
    """scene-linear Display P3 (0.18 = mid gray) -> the LUT's BT.709 picture, 0..1"""
    fgamut = colour.RGB_to_RGB(linear_p3, 'Display P3', 'F-Gamut')
    flog2 = colour.models.log_encoding_FLog2(np.maximum(fgamut, 0))      # reflection in, full-range code value out
    return np.clip(lut.apply(np.clip(flog2, 0, 1), interpolator=colour.algebra.table_interpolation_tetrahedral), 0, 1)
    # ponytail: the result is BT.709 video (gamma about 2.4) written untagged and shown as sRGB, as editors show it;
    # add a 2.4 -> sRGB re-encode if it must match a Fuji JPEG's tone exactly.


def read(path):
    import OpenImageIO as oiio
    a = oiio.ImageInput.open(str(path)); s = a.spec(); px = a.read_image('float'); a.close()
    return np.asarray(px).reshape(s.height, s.width, s.nchannels)[..., :3].astype(np.float64)


def write(path, img):
    import OpenImageIO as oiio
    a = np.clip(img, 0, 1).astype(np.float32); o = oiio.ImageOutput.create(str(path))
    o.open(str(path), oiio.ImageSpec(a.shape[1], a.shape[0], 3, 'uint16')); o.write_image(a); o.close()


def selftest(all_luts):
    ramp = np.repeat((0.18 * 2.0 ** np.arange(-6, 5, 0.5))[None, :, None], 3, axis=2)      # -6..+4.5 EV round mid gray
    out = develop(ramp, colour.read_LUT(str(all_luts['WDR-709'])))[0]
    assert np.abs(out - out.mean(1, keepdims=True)).max() < 0.01, 'the neutral LUT tinted a gray ramp: wrong gamut or encoding'
    assert np.all(np.diff(out[:, 1]) >= -1e-4), 'the neutral LUT is not monotonic on a gray ramp'
    mid = out[12, 1]
    assert 0.35 < mid < 0.55, f'mid gray came out at {mid:.3f}: wrong range or log curve'
    assert out[0, 1] < 0.03 and out[-1, 1] > 0.9, f'black {out[0, 1]:.3f} / white {out[-1, 1]:.3f} are off'
    print(f'ok: gray stays gray, mid gray {mid:.3f}, -6EV {out[0, 1]:.3f}, +4.5EV {out[-1, 1]:.3f}')


def sheet(cells, path, cols=4):
    from PIL import Image, ImageDraw, ImageFont
    ims = [(n, Image.open(f).convert('RGB')) for n, f in cells]; w, h = ims[0][1].size; pad = 40
    S = Image.new('RGB', (cols * w, -(-len(ims) // cols) * (h + pad)), 'white'); d = ImageDraw.Draw(S)
    try: font = ImageFont.truetype('/System/Library/Fonts/Hiragino Sans GB.ttc', 22)
    except OSError: font = ImageFont.load_default()
    for i, (n, im) in enumerate(ims):
        x, y = i % cols * w, i // cols * (h + pad); S.paste(im, (x, y)); d.text((x + 8, y + h + 8), n, fill='black', font=font)
    S.save(path, quality=90)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('photo', nargs='?'); ap.add_argument('sims', nargs='*'); ap.add_argument('--luts', required=True)
    ap.add_argument('--out', default='fujilut-out'); ap.add_argument('--ev', type=float, default=0.0)
    ap.add_argument('--long-edge', type=int, default=1600); ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    all_luts = luts(a.luts)
    if a.selftest: return selftest(all_luts)
    if not a.photo: ap.error('a photo, or --selftest')
    if bad := [s for s in a.sims if s not in all_luts]: sys.exit(f'unknown simulation {bad}; there are: {", ".join(all_luts)}')
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)

    def solbe(dst, *extra):
        r = subprocess.run([str(BIN), a.photo, '-o', str(dst), '--no-film', '--long-edge', str(a.long_edge), '--ev', str(a.ev), *extra], capture_output=True, text=True)
        if r.returncode: sys.exit(f'solbe-film: {r.stderr.strip() or r.stdout.strip()}')
    solbe(out / 'linear.tiff', '--float'); solbe(out / 'no-film.jpg')
    lin = read(out / 'linear.tiff')
    cells = [('不过胶片', out / 'no-film.jpg')]
    for name in a.sims or all_luts:
        write(out / f'{name}.png', develop(lin, colour.read_LUT(str(all_luts[name]))))
        cells.append((f'Fuji {name}', out / f'{name}.png')); print(out / f'{name}.png', flush=True)
    sheet(cells, out / 'sheet.jpg'); print(out / 'sheet.jpg')


if __name__ == '__main__':
    main()
