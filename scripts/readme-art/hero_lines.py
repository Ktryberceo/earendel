"""Alternative README hero: a landscape of thin lines, each one a wave, under one star.
Run: python3 scripts/readme-art/hero_lines.py <repo root>. Writes assets/readme/alt/hero-lines.svg."""
import math, pathlib, re, sys
root = pathlib.Path(sys.argv[1])
logo = (root / 'assets/brand/final/earendel-logo-night.svg').read_text()
inner = re.search(r'</title>(.*)</svg>', logo, re.S).group(1)
W, H = 1280, 600
NIGHT, ICE, PAPER = '#081321', '#C7E6F3', '#F2F5F7'
P = 640
SX, SY = 1036, 138
def f(u, i):   # periodic in u with period 1: a few harmonics, different on each line
    return (math.sin(2*math.pi*(u + .07*i)) + .45*math.sin(2*math.pi*(2*u - .11*i)) + .22*math.sin(2*math.pi*(3*u + .05*i*i % 1)))
def line(y0, amp, i):
    n, d = 96, ''
    for k in range(n + 1):
        x = -P + k * (3 * P / n)
        d += ('M' if k == 0 else 'L') + f'{x:.0f} {y0 - amp * (1 + f(x / P, i)) :.1f} '
    return d + f'L{2*P} {H + 40} L{-P} {H + 40} Z'
o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-labelledby="t d">',
     '<title id="t">Earendel</title><desc id="d">The Earendel mark over a landscape drawn with thin lines, each one a slow wave, under one star.</desc>',
     f'''<defs>
<radialGradient id="halo" cx="50%" cy="50%" r="50%"><stop offset="0" stop-color="{ICE}" stop-opacity=".5"/><stop offset="1" stop-color="{ICE}" stop-opacity="0"/></radialGradient>
<linearGradient id="left" x1="0" x2="1"><stop offset="0" stop-color="{NIGHT}" stop-opacity=".9"/><stop offset=".45" stop-color="{NIGHT}" stop-opacity=".4"/><stop offset=".62" stop-color="{NIGHT}" stop-opacity="0"/></linearGradient>
<clipPath id="r"><rect width="{W}" height="{H}" rx="18"/></clipPath>
</defs>''',
     f'<g clip-path="url(#r)"><rect width="{W}" height="{H}" fill="{NIGHT}"/>']
# the star: a point, a halo, and thin rings that widen and fade
o.append(f'<circle cx="{SX}" cy="{SY}" r="120" fill="url(#halo)"/>')
for b in (0, 2.7, 5.4):
    o.append(f'<circle cx="{SX}" cy="{SY}" r="8" fill="none" stroke="{ICE}" stroke-width="1"><animate attributeName="r" values="8;150" dur="8s" begin="{b}s" repeatCount="indefinite"/><animate attributeName="opacity" values=".7;0" dur="8s" begin="{b}s" repeatCount="indefinite"/></circle>')
o.append(f'<path d="M{SX} {SY-46} C{SX+2} {SY-8} {SX+8} {SY-2} {SX+46} {SY} C{SX+8} {SY+2} {SX+2} {SY+8} {SX} {SY+46} C{SX-2} {SY+8} {SX-8} {SY+2} {SX-46} {SY} C{SX-8} {SY-2} {SX-2} {SY-8} {SX} {SY-46} Z" fill="{PAPER}"/>')
N = 30
for i in range(N):
    t = i / (N - 1)                 # 0 far, 1 near
    y0 = 440 + (t ** 1.6) * 210
    amp = 4 + 30 * t ** 1.4
    op = .16 + .74 * t
    dur = 70 - 44 * t               # near lines move faster
    way = P if i % 2 == 0 else -P
    o.append(f'<path d="{line(y0, amp, i)}" fill="{NIGHT}" stroke="{ICE}" stroke-opacity="{op:.2f}" stroke-width="{0.8 + .9*t:.2f}" stroke-linejoin="round"><animateTransform attributeName="transform" type="translate" from="{0 if way > 0 else P} 0" to="{way if way > 0 else 0} 0" dur="{dur:.0f}s" repeatCount="indefinite"/></path>')
o.append(f'<rect width="{W}" height="300" fill="url(#left)"/>')
o.append(f'<g transform="translate(76 76) scale(.5)">{inner}</g>')
font = "font-family=\"-apple-system,BlinkMacSystemFont,'SF Pro Display','Segoe UI',Helvetica,Arial,sans-serif\""
mono = "font-family=\"ui-monospace,'SF Mono',SFMono-Regular,Menlo,Consolas,monospace\""
o.append(f'<text x="100" y="312" {font} font-size="32" fill="{PAPER}">A workshop for your Mac.</text>')
o.append(f'<text x="100" y="354" {font} font-size="32" fill="{ICE}">The models run here.</text>')
o.append(f'<text x="100" y="398" {mono} font-size="13" letter-spacing="2" fill="{ICE}" opacity=".7">LOCAL  ·  OPEN WEIGHTS  ·  WORKS WITHOUT A NETWORK  ·  AGPL-3.0</text>')
o.append('</g></svg>')
(root / 'assets/readme/alt/hero-lines.svg').write_text('\n'.join(o))
