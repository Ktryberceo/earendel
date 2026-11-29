"""README figure: the story of a job, on the same field of dots as the hero.
Run: python3 scripts/readme-art/job.py <repo root> [still.svg]. Writes assets/readme/job.svg."""
import math, pathlib, re, sys
root = pathlib.Path(sys.argv[1])
W, H = 1280, 600
NIGHT, ICE, PAPER, DIM, OK = '#081321', '#C7E6F3', '#F2F5F7', '#7d93a6', '#9fdcc0'
STEP, P = 12, 640
font = "font-family=\"-apple-system,BlinkMacSystemFont,'SF Pro Text','Segoe UI',Helvetica,Arial,sans-serif\""
mono = "font-family=\"ui-monospace,'SF Mono',SFMono-Regular,Menlo,Consolas,monospace\""
rows = [  # (who, verb, what, result)
 ('you', '', 'Make me a tool that renames my photos by the date they were taken.', ''),
 ('arc', 'plan', 'read the dates, build the new names, try it on copies', ''),
 ('', 'write', 'src/main.rs', ''),
 ('', 'run', 'cargo test', '6 passed'),
 ('', 'run', 'photo-rename samples/', '12 files renamed'),
 ('', 'deliver', 'what ran, and what came out', ''),
 ('you', '', 'Keep the old name at the end.', ''),
 ('arc', 'edit', 'src/main.rs', ''),
 ('', 'run', 'cargo test', '7 passed'),
 ('', 'deliver', 'the change, tried on the same photos', ''),
]
T = 17.0
def ribbon(y0, amp, phase):
    d, n = '', 36
    for k in range(n + 1):
        px = -P + k * (3 * P / n)
        d += ('M' if k == 0 else 'L') + f'{px:.0f} {y0 + amp * math.sin(2 * math.pi * px / P + phase):.1f} '
    return d
o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-labelledby="t d">',
 '<title id="t">The story of a job</title><desc id="d">A person asks Arc for a small tool. Arc plans, writes, runs the tests and the tool, and delivers what ran and what came out. The person asks for a change and Arc makes it.</desc>',
 f'''<defs>
<pattern id="dots" width="{STEP}" height="{STEP}" patternUnits="userSpaceOnUse"><circle cx="{STEP/2}" cy="{STEP/2}" r="2.4" fill="#fff"/></pattern>
<pattern id="fine" width="{STEP}" height="{STEP}" patternUnits="userSpaceOnUse"><circle cx="{STEP/2}" cy="{STEP/2}" r="1" fill="{ICE}"/></pattern>
<mask id="m"><rect width="{W}" height="{H}" fill="url(#dots)"/></mask>
<filter id="soft" x="-20%" y="-60%" width="140%" height="220%"><feGaussianBlur stdDeviation="2.5"/></filter>
<linearGradient id="veil" x1="0" x2="1"><stop offset="0" stop-color="{NIGHT}" stop-opacity=".96"/><stop offset=".62" stop-color="{NIGHT}" stop-opacity=".9"/><stop offset="1" stop-color="{NIGHT}" stop-opacity=".25"/></linearGradient>
<clipPath id="r"><rect width="{W}" height="{H}" rx="18"/></clipPath>
</defs>''',
 f'<g clip-path="url(#r)"><rect width="{W}" height="{H}" fill="{NIGHT}"/><rect width="{W}" height="{H}" fill="url(#fine)" opacity=".10"/>',
 '<g mask="url(#m)">']
for y0, amp, ph, sw, op in [(300, 150, 0.0, 26, .75), (300, 150, 0.5, 14, .5), (300, 150, 1.0, 8, .35), (300, 150, -0.5, 10, .35)]:
    o.append(f'<g filter="url(#soft)" opacity="{op}"><path d="{ribbon(y0, amp, ph)}" fill="none" stroke="{ICE}" stroke-width="{sw}"><animateTransform attributeName="transform" type="translate" from="0 0" to="{P} 0" dur="34s" repeatCount="indefinite"/></path></g>')
o.append('</g>')
o.append(f'<rect width="{W}" height="{H}" fill="url(#veil)"/>')
o.append(f'<text x="64" y="58" {mono} font-size="13" letter-spacing="2" fill="{ICE}" opacity=".7">THE STORY OF A JOB</text>')
X0 = 66   # the line of dots that the story lights, one per step
y, n, ys = 118, len(rows), []
for i, r in enumerate(rows):
    ys.append(y)
    y += 40 if not (i + 1 < n and rows[i + 1][0] == 'you') else 58
for yy in range(ys[0], ys[-1] + 1, STEP):
    o.append(f'<circle cx="{X0}" cy="{yy - 5}" r="1.2" fill="{ICE}" opacity=".28"/>')
for i, (who, verb, what, res) in enumerate(rows):
    y = ys[i]
    t0 = 0.6 + i * 1.3
    k0, k1 = t0 / T, min((t0 + .4) / T, .96)
    fade = f'<animate attributeName="opacity" values="0;0;1;1;0" keyTimes="0;{k0:.4f};{k1:.4f};.96;1" dur="{T}s" repeatCount="indefinite"/>'
    g = [f'<g opacity="0">{fade}']
    big = who != ''
    g.append(f'<circle cx="{X0}" cy="{y - 5}" r="{6 if big else 3.6}" fill="{PAPER if who == "you" else ICE}"/>')
    if who == 'you':
        g.append(f'<text x="100" y="{y}" {font} font-size="19" font-weight="600" fill="{PAPER}">{what}</text>')
    else:
        g.append(f'<text x="100" y="{y}" {mono} font-size="16" fill="{ICE}">{verb}</text>')
        g.append(f'<text x="196" y="{y}" {mono} font-size="16" fill="{PAPER}" opacity=".88">{what}</text>')
        if res:
            g.append(f'<text x="{W - 64}" y="{y}" text-anchor="end" {mono} font-size="16" fill="{OK}">{res}</text>')
    g.append('</g>')
    o.append(''.join(g))
o.append(f'<text x="64" y="{H - 34}" {font} font-size="16" fill="{DIM}">Arc shows what ran. You decide whether it is right.</text>')
o.append('</g></svg>')
svg = '\n'.join(o)
(root / 'assets/readme/job.svg').write_text(svg)
if len(sys.argv) > 2:   # a still with every row lit, to look at
    still = re.sub(r'<animate attributeName="opacity" values="0;0;1;1;0"[^>]*/>', '', svg).replace('<g opacity="0">', '<g opacity="1">')
    pathlib.Path(sys.argv[2]).write_text(still)
