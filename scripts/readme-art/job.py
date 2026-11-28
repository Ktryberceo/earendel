import sys, pathlib
root = pathlib.Path(sys.argv[1])
W, H = 1280, 548
NIGHT, ICE, PAPER, DIM, OK = '#081321', '#C7E6F3', '#F2F5F7', '#6f8496', '#9fdcc0'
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
T = 16.0  # loop seconds
o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-labelledby="t d">',
 '<title id="t">The story of a job</title><desc id="d">A person asks Arc for a small tool. Arc plans, writes, runs the tests and the tool, and delivers what ran and what came out. The person asks for a change and Arc makes it.</desc>',
 f'<rect width="{W}" height="{H}" rx="18" fill="{NIGHT}"/>',
 f'<rect x="1" y="1" width="{W-2}" height="{H-2}" rx="17" fill="none" stroke="{ICE}" stroke-opacity=".14"/>',
 f'<circle cx="34" cy="32" r="6" fill="{ICE}" opacity=".25"/><circle cx="56" cy="32" r="6" fill="{ICE}" opacity=".25"/><circle cx="78" cy="32" r="6" fill="{ICE}" opacity=".25"/>',
 f'<text x="{W/2}" y="37" text-anchor="middle" {mono} font-size="14" fill="{DIM}" letter-spacing="1">the story of a job</text>',
 f'<line x1="0" y1="60" x2="{W}" y2="60" stroke="{ICE}" stroke-opacity=".12"/>']
y = 104
n = len(rows)
for i, (who, verb, what, res) in enumerate(rows):
    t0 = 0.6 + i * 1.25
    k0, k1, k2 = t0 / T, min((t0 + .35) / T, .97), .97
    anim = f'<animate attributeName="opacity" values="0;0;1;1;0" keyTimes="0;{k0:.4f};{k1:.4f};{k2:.2f};1" dur="{T}s" repeatCount="indefinite"/>'
    g = [f'<g opacity="0">{anim}']
    if who:
        col = PAPER if who == 'you' else ICE
        g.append(f'<text x="64" y="{y}" {mono} font-size="17" font-weight="600" fill="{col}">{who}</text>')
    if who == 'you':
        g.append(f'<text x="132" y="{y}" {mono} font-size="17" fill="{PAPER}">{what}</text>')
    else:
        g.append(f'<text x="132" y="{y}" {mono} font-size="17" fill="{ICE}">{verb}</text>')
        g.append(f'<text x="240" y="{y}" {mono} font-size="17" fill="{PAPER}" opacity=".86">{what}</text>')
        if res:
            g.append(f'<text x="{W-64}" y="{y}" text-anchor="end" {mono} font-size="17" fill="{OK}">{res}</text>')
    g.append('</g>')
    o.append(''.join(g))
    y += 38 if not (i + 1 < n and rows[i + 1][0] == 'you') else 52
o.append(f'<text x="64" y="{H-28}" {mono} font-size="14" fill="{DIM}">Arc shows what ran. You decide whether it is right.</text>')
o.append(f'<rect x="{W-84}" y="{H-42}" width="10" height="18" fill="{ICE}"><animate attributeName="opacity" values="1;0;1" dur="1.1s" repeatCount="indefinite"/></rect>')
o.append('</svg>')
(root/'assets/readme/job.svg').write_text('\n'.join(o))
# still frame for the preview: all rows visible
still = '\n'.join(o).replace('<g opacity="0">', '<g opacity="1">')
import re
still = re.sub(r'<animate attributeName="opacity" values="0;0;1;1;0"[^>]*/>', '', still)
pathlib.Path(sys.argv[2]).write_text(still)
