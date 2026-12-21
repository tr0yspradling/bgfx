"""ENV-04 motion diagnostics on packed display values, before movie encoding.

This checks temporal continuity, not physical accuracy or artistic approval.
The independent rotation oracle and human playback review are still required.
"""
import csv
import json
from pathlib import Path

import numpy as np


# Inset rectangles within the subjects in the fixed 1920 x 1280 design.
# Use more columns on the strip to avoid averaging sharp and rough ends together.
REGIONS = {
    'paint': (350, 415, 150, 150, 6, 6),
    'metal': (960, 415, 160, 160, 6, 6),
    'ceramic': (1570, 415, 150, 150, 6, 6),
    'chrome': (180, 979, 64, 64, 4, 4),
    'matte': (485, 979, 64, 64, 4, 4),
    'strip': (1270, 979, 540, 75, 18, 3),
}


def _measure(frames, region):
    cx, cy, rx, ry, cols, rows = region
    scale = frames.shape[2] / 1920
    # Center the grid and round tile extents down to integral pixels.
    tw, th = int(2*rx*scale/cols), int(2*ry*scale/rows)
    w, h = tw*cols, th*rows
    x, y = round(cx*scale-w/2), round(cy*scale-h/2)
    view = frames[:, y:y+h, x:x+w, :3]
    first = view[0].astype(np.int16)
    previous = view[-1].astype(np.int16)
    low, high = first.copy(), first.copy()
    count = len(frames)
    steps = np.empty(count)
    local = np.empty((count, rows, cols))
    contrast = 0.
    for degree, frame in enumerate(view):
        current = frame.astype(np.int16)
        diff = np.abs(current-previous)
        steps[degree] = diff.mean()
        # Cap individual changes to keep a tiny moving sun from dominating a tile.
        local[degree] = np.minimum(diff, 16).reshape(rows, th, cols, tw, 3).mean(axis=(1, 3, 4))
        np.minimum(low, current, out=low)
        np.maximum(high, current, out=high)
        if degree % (count//12) == 0:
            contrast = max(contrast, float((current-first).reshape(-1, 3).std(axis=0).mean()))
        previous = current
    grid = dict(x=x, y=y, tile_width=tw, tile_height=th, rows=rows, columns=cols)
    return grid, steps, local, float((high-low).mean()), contrast


def _neighbors(a):
    # Compare with nearby transitions at the same location, including the loop.
    return np.median([np.roll(a, i, axis=0) for i in range(-6, 7) if i], axis=0)


def analyze(path: Path, dest: Path, sky: str, width=1440, height=960, *, count=360):
    if count not in (360,1440) or width < 192 or 2*width != 3*height or path.stat().st_size != count*width*height*4:
        raise ValueError('invalid size for packed 3:2 frames')
    delta = 1 if count==360 else .25
    frames = np.memmap(path, mode='r', dtype=np.uint8, shape=(count, height, width, 4))
    wrap = path.with_suffix('.wrap')
    if wrap.exists() and (wrap.stat().st_size != frames[0].nbytes or wrap.read_bytes() != frames[0].tobytes()):
        raise ValueError('wrap must be one exact repeat of frame zero')
    for degree, frame in enumerate(frames):
        if frame[..., 3].min() != 255:
            raise ValueError(f'invalid alpha at {degree}')

    dest.mkdir(parents=True, exist_ok=True)
    regions, failures = {}, []
    report = dict(sky=sky, frames=count, delta_deg=delta, width=width, height=height,
                  wrap_checked=wrap.exists(), regions=regions, failures=failures)
    with (dest/f'{sky}-motion.csv').open('w', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['region', 'from_deg', 'to_deg', 'mae', 'neighbor_mae',
                         'worst_excess_tile_capped_mae', 'tile_x', 'tile_y', 'tile_neighbor', 'flag'])
        for name, region in REGIONS.items():
            grid, steps, local, span, contrast = _measure(frames, region)
            typical, baseline = _neighbors(steps), _neighbors(local)
            # Conservative gross defect limits in 8-bit display codes. Report
            # smaller isolated tile changes for review even when the mean passes.
            jump = steps > np.maximum(1., 5*typical)
            excess = local - 4*baseline
            worst = excess.reshape(count, -1).argmax(axis=1)
            flags = []
            for i, index in enumerate(worst):
                row, col = divmod(int(index), grid['columns'])
                score = excess[i, row, col]
                flag = ''
                if steps[i] == 0:
                    flag = 'frozen'
                elif jump[i] or score > 9:
                    flag = 'jump'
                elif score > 4:
                    flag = 'inspect'
                if flag:
                    flags.append(i*delta)
                    if flag != 'inspect':
                        failures.append(f'{name} {(i-1)%count*delta}->{i*delta} {flag}')
                writer.writerow([name, (i-1)%count*delta, i*delta, steps[i], typical[i], local[i, row, col],
                                 col, row, baseline[i, row, col], flag])
            if span < 1.5 or contrast < .25:
                failures.append(f'{name} weak or uniform motion')
            regions[name] = dict(grid=grid, mean_pixel_range=span, peak_spatial_std_delta=contrast,
                                 median_mae=float(np.median(steps)), max_mae=float(steps.max()),
                                 worst_to_deg=int(steps.argmax())*delta, seam_mae=float(steps[0]),
                                 flagged_to_deg=flags)
    (dest/f'{sky}-motion.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
    if failures:
        raise ValueError(', '.join(failures[:4]))
    return report
