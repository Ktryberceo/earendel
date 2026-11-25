"""Places the providers' official logos on their 64x64 tiles: centred on the mark's own bounding box,
the longer side 40 units (12 units of padding on that side for every logo). Prints, for each logo,
the translate and scale the tile SVG (packaging/provider-icons/*.svg) and the native drawing
(`ProviderIcon.logo`, packaging/ProvidersPage.swift) use. Paths: absolute M L H V C Q Z only.

    python3 scripts/provider_logo_layout.py packaging/provider-icons/openai.svg ...
"""
import re
import sys

TILE, MARK = 64.0, 40.0


def points(d):
    """Every point the path passes through, with its curves sampled."""
    tokens = re.findall(r'[MLHVCQZmlhvcqz]|-?\d*\.?\d+(?:e-?\d+)?', d)
    out, i, cmd, cur = [], 0, 'M', (0.0, 0.0)

    def num():
        nonlocal i
        i += 1
        return float(tokens[i - 1])

    while i < len(tokens):
        if tokens[i].isalpha():
            cmd = tokens[i]
            i += 1
            if cmd in 'Zz':
                continue
        if cmd == 'M':
            cur = (num(), num()); cmd = 'L'
        elif cmd == 'L':
            cur = (num(), num())
        elif cmd == 'H':
            cur = (num(), cur[1])
        elif cmd == 'V':
            cur = (cur[0], num())
        elif cmd == 'C':
            a, b, p = (num(), num()), (num(), num()), (num(), num())
            for k in range(1, 41):
                t = k / 40; u = 1 - t
                out.append(tuple(u**3 * cur[j] + 3 * u * u * t * a[j] + 3 * u * t * t * b[j] + t**3 * p[j] for j in (0, 1)))
            cur = p
        elif cmd == 'Q':
            q, p = (num(), num()), (num(), num())
            for k in range(1, 41):
                t = k / 40; u = 1 - t
                out.append(tuple(u * u * cur[j] + 2 * u * t * q[j] + t * t * p[j] for j in (0, 1)))
            cur = p
        else:
            raise ValueError(f'unsupported command {cmd}')
        out.append(cur)
    return out


def layout(paths):
    pts = [p for d in paths for p in points(d)]
    x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
    y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
    scale = MARK / max(x1 - x0, y1 - y0)
    tx = TILE / 2 - (x0 + x1) / 2 * scale
    ty = TILE / 2 - (y0 + y1) / 2 * scale
    return round(tx, 3), round(ty, 3), round(scale, 6), (x0, y0, x1, y1)


if __name__ == '__main__':
    for name in sys.argv[1:]:
        paths = re.findall(r'<path d="([^"]+)"', open(name).read())
        print(name, *layout(paths))
