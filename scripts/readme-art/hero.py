import random, re, math, sys, pathlib
root = pathlib.Path(sys.argv[1])
logo = (root/'assets/brand/final/earendel-logo-night.svg').read_text()
inner = re.search(r'</title>(.*)</svg>', logo, re.S).group(1)
W, H = 1280, 560
rnd = random.Random(27)
NIGHT, ICE, PAPER = '#081321', '#C7E6F3', '#F2F5F7'
o = []
o.append(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-labelledby="t d">')
o.append('<title id="t">Earendel</title><desc id="d">The Earendel mark on a night sky: one bright star, and waves of light crossing the field.</desc>')
o.append(f'''<defs>
<radialGradient id="glow" cx="78%" cy="24%" r="55%"><stop offset="0" stop-color="#16324a" stop-opacity=".9"/><stop offset="1" stop-color="{NIGHT}" stop-opacity="0"/></radialGradient>
<radialGradient id="halo" cx="50%" cy="50%" r="50%"><stop offset="0" stop-color="{ICE}" stop-opacity=".55"/><stop offset="1" stop-color="{ICE}" stop-opacity="0"/></radialGradient>
<linearGradient id="fade" x1="0" x2="1"><stop offset="0" stop-color="{ICE}" stop-opacity="0"/><stop offset=".25" stop-color="{ICE}" stop-opacity="1"/><stop offset=".8" stop-color="{ICE}" stop-opacity="1"/><stop offset="1" stop-color="{ICE}" stop-opacity="0"/></linearGradient>
<clipPath id="r"><rect width="{W}" height="{H}" rx="18"/></clipPath>
</defs>''')
o.append(f'<g clip-path="url(#r)"><rect width="{W}" height="{H}" fill="{NIGHT}"/><rect width="{W}" height="{H}" fill="url(#glow)"/>')
# stars
for i in range(190):
    x, y = rnd.uniform(0, W), rnd.uniform(0, H)
    r = rnd.choice([.6, .6, .8, .8, 1, 1.2, 1.6])
    a = rnd.uniform(.15, .75)
    if rnd.random() < .22:
        d = rnd.uniform(3, 8); b = rnd.uniform(0, 6)
        o.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{PAPER}" opacity="{a:.2f}"><animate attributeName="opacity" values="{a:.2f};{a*.2:.2f};{a:.2f}" dur="{d:.1f}s" begin="{b:.1f}s" repeatCount="indefinite"/></circle>')
    else:
        o.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{PAPER}" opacity="{a:.2f}"/>')
# waves of light: the mark's curve, stretched across the field
def wave(y0, amp, phase, n=5):
    pts = []
    step = (W + 400) / (n * 2)
    x = -200
    d = f'M{x:.0f} {y0 + amp*math.sin(phase):.1f}'
    for k in range(n * 2):
        x2 = x + step
        ya = y0 + amp * (1 if k % 2 == 0 else -1)
        d += f' C{x + step*.5:.0f} {y0 - ya + y0:.1f} {x + step*.5:.0f} {ya:.1f} {x2:.0f} {ya:.1f}'
        x = x2
    return d
for i, (y0, amp, op, sw, dur) in enumerate([(430, 34, .50, 2.2, 26), (455, 22, .28, 1.4, 34), (402, 46, .16, 1.2, 42), (480, 14, .14, 1, 30)]):
    o.append(f'<path d="{wave(y0, amp, i)}" fill="none" stroke="url(#fade)" stroke-width="{sw}" opacity="{op}" stroke-dasharray="340 46 180 34"><animate attributeName="stroke-dashoffset" from="0" to="-600" dur="{dur}s" repeatCount="indefinite"/></path>')
# the star
sx, sy = 1010, 132
o.append(f'<g transform="translate({sx} {sy})"><circle r="74" fill="url(#halo)"><animate attributeName="r" values="64;84;64" dur="7s" repeatCount="indefinite"/></circle>')
o.append(f'<path d="M0 -58 C3 -10 10 -3 58 0 C10 3 3 10 0 58 C-3 10 -10 3 -58 0 C-10 -3 -3 -10 0 -58 Z" fill="{PAPER}"><animateTransform attributeName="transform" type="scale" values="1;1.12;1" dur="7s" repeatCount="indefinite"/></path>')
o.append(f'<circle r="5" fill="#fff"/></g>')
# logo and words
o.append(f'<g transform="translate(76 66) scale(.5)">{inner}</g>')
font = "font-family=\"-apple-system,BlinkMacSystemFont,'SF Pro Text','Segoe UI',Helvetica,Arial,sans-serif\""
mono = "font-family=\"ui-monospace,'SF Mono',SFMono-Regular,Menlo,Consolas,monospace\""
o.append(f'<text x="100" y="296" {font} font-size="30" fill="{PAPER}">A workshop for your Mac.</text>')
o.append(f'<text x="100" y="336" {font} font-size="30" fill="{ICE}">The models run here.</text>')
o.append(f'<text x="100" y="520" {mono} font-size="14" letter-spacing="1.5" fill="{ICE}" opacity=".7">LOCAL  ·  OPEN WEIGHTS  ·  WORKS WITHOUT A NETWORK  ·  AGPL-3.0</text>')
o.append('</g></svg>')
(root/'assets/readme/hero.svg').write_text('\n'.join(o))
