"""Visual components shared by local previews and exports; no remote assets."""
import html
import re
from urllib.parse import quote

from . import pipeline_web


def color_seguro(color, fallback):
    return color if isinstance(color, str) and re.fullmatch(r"#[\da-fA-F]{6}", color) else fallback


def portada(figure, prefix, sector_label):
    """Render a business image, or intentionally designed non-photographic artwork."""
    if not figure.get("image"):
        return ('<div class="visual visual--abstract" aria-hidden="true">'
                '<div class="arch a1"></div><div class="arch a2"></div><div class="arch a3"></div>'
                '<span>%s</span></div>') % html.escape(sector_label)
    caption = html.escape(figure.get("caption") or sector_label)
    credit = html.escape(figure.get("credit") or "")
    aviso = 'Imagen ilustrativa' if figure.get("illustrative") else ''
    pie = ' · '.join(x for x in (aviso, credit) if x)
    return ('<figure class="visual visual--photo">%s%s</figure>'
            % (imagen(figure, prefix, sector_label, eager=True), '<figcaption>%s</figcaption>' % pie if pie else ''))


def imagen(figure, prefix, fallback, *, eager=False):
    src = html.escape(figure.get("embedded") or (prefix + quote(figure["image"], safe="/")))
    label = html.escape(figure.get("caption") or fallback)
    img = '<img src="%s" alt="%s" %s>' % (src, label, 'fetchpriority="high"' if eager else 'loading="lazy"')
    pos = figure.get("tile")
    return ('<div class="photo-tile tile-%d">%s</div>' % (pos, img)
            if type(pos) is int and 0 <= pos <= 3 else img)


def perfil(sector):
    _, etiqueta, color, ejemplos = pipeline_web.SECTORES.get(sector, pipeline_web.GENERICA)
    # Different visual treatments, with safe local fallbacks for unfamiliar sectors.
    tonos = {
        "peluqueria": "#f0d7cf", "estetica": "#efdfe9", "restaurante": "#f4d8ba",
        "cafeteria": "#f0dfc7", "panaderia": "#f4dfc6", "floristeria": "#dce9d5",
        "ropa": "#e9e1ef", "gimnasio": "#dce8f1", "dentista": "#d8edf0",
        "fisioterapia": "#dcebe1", "veterinario": "#e1ead5", "taller": "#dde4ed",
        "inmobiliaria": "#e4e0ed",
    }
    return etiqueta, color, tonos.get(sector, "#dce9e8"), ejemplos


CSS = """
*{box-sizing:border-box}
body{margin:0;background:#f8f6f1;color:#201d1b;font:1rem/1.6 system-ui,Segoe UI,sans-serif}
html{scroll-behavior:smooth}
a{color:inherit;text-underline-offset:.2em}
a:focus-visible,button:focus-visible,input:focus-visible,select:focus-visible,summary:focus-visible{outline:3px solid #185ca8;outline-offset:3px}
.wrap{width:min(1120px,100% - 3rem);margin-inline:auto}
.top{display:flex;align-items:center;justify-content:space-between;gap:1rem;padding-block:1.2rem;border-bottom:1px solid #ddd6cf}
.brand{border-inline-start:4px solid var(--p);padding-inline-start:.6rem;font-weight:780;overflow-wrap:anywhere;letter-spacing:-.02em}
.top nav{display:flex;gap:.45rem 1.15rem;flex-wrap:wrap;font-size:.93rem}
.top nav a{text-decoration:none}.top nav a:hover{text-decoration:underline}
.editorial-note{font-size:.875rem;color:#554b45}.export-draft{padding:.5rem 1rem;background:#fff0cd;color:#3f2a13;text-align:center;font-size:.85rem;font-weight:650}
.hero{display:grid;grid-template-columns:1.05fr .95fr;align-items:center;gap:clamp(1.5rem,5vw,4.75rem);padding-block:clamp(2rem,7vw,5.25rem)}
.hero .copy{min-width:0}
.kicker,.num{display:block;font-size:.74rem;letter-spacing:.13em;text-transform:uppercase;font-weight:750;color:#50453e}
.kicker{margin:0 0 .65rem}
h1,h2{font-family:Georgia,Cambria,serif;font-weight:500;line-height:1.02;overflow-wrap:anywhere;letter-spacing:-.045em;margin:0 0 1rem}
h1{font-size:clamp(2.6rem,6.6vw,5.8rem)}h2{font-size:clamp(1.95rem,4.2vw,3.55rem)}
p{overflow-wrap:anywhere}.lede{font-size:clamp(1rem,2vw,1.22rem);max-width:44ch;color:#554b45}
.actions{display:flex;flex-wrap:wrap;gap:.65rem;margin-top:1.4rem}
.btn{display:inline-flex;align-items:center;gap:.5rem;background:#24201e;color:#fff;border:1px solid #24201e;border-radius:.5rem;padding:.68rem 1rem;font:inherit;font-weight:690;text-decoration:none;cursor:pointer}
.btn.alt{background:transparent;color:#24201e}
figure{margin:0}.visual{border-radius:1rem;overflow:hidden;position:relative;min-width:0}
.visual--photo img{width:100%;aspect-ratio:5/4;object-fit:cover;display:block}
.photo-tile{aspect-ratio:3/2;position:relative;overflow:hidden;border-radius:.75rem}
.visual--photo .photo-tile{border-radius:0}
.visual--photo .photo-tile img,.gal .photo-tile img{width:200%;height:200%;position:absolute;max-width:none;object-fit:fill;border-radius:0}
.tile-0 img,.tile-2 img{left:0}.tile-1 img,.tile-3 img{left:-100%}.tile-0 img,.tile-1 img{top:0}.tile-2 img,.tile-3 img{top:-100%}
.visual--photo figcaption{padding:.4rem .8rem;background:#25201f;color:#fff;font-size:.8rem}
.visual--abstract{isolation:isolate;aspect-ratio:5/4;background:var(--p);color:#fff}
.visual--abstract .arch{border-radius:50% 50% 4% 4%;position:absolute;transform:rotate(25deg)}
.a1{background:var(--soft);width:60%;height:100%;left:18%;top:9%;opacity:.94}
.a2{background:#211b1b;width:39%;height:86%;left:43%;top:32%;opacity:.74}
.a3{border:2px solid #fff9;width:54%;height:100%;left:29%;top:11%}
.visual--abstract span{position:absolute;inset:auto 0 0;padding:.75rem 1rem;background:#201b19e8;color:#fff;font-size:.76rem;letter-spacing:.11em;text-transform:uppercase}
.panel{padding-block:clamp(2rem,5vw,4.35rem);border-top:1px solid #ddd6cf}
.panel>p{max-width:68ch}.band{background:var(--soft);padding:clamp(1.2rem,4vw,2.4rem);border-radius:1rem}
.cards,.gal,.facts{list-style:none;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,14rem),1fr));gap:.9rem;margin:1.4rem 0 0}
.cards li,.facts li{counter-increment:card;background:white;border:1px solid #ddd6cf;border-radius:.85rem;padding:1.15rem;overflow-wrap:anywhere}
.cards li::before{content:counter(card,decimal-leading-zero);display:block;font-size:.75rem;color:#61534c;letter-spacing:.08em;margin-bottom:.65rem}
.cards strong,.facts strong{display:block;font-weight:720;font-size:1.09rem;line-height:1.25}
.cards small{display:block;margin-top:.4rem;color:#584a41}
.gal img{display:block;width:100%;aspect-ratio:4/3;object-fit:cover;border-radius:.75rem}.gal figcaption{font-size:.875rem;margin:.5rem .1rem}
.tag{display:inline-block;color:#3d2c20;background:#eee3d7;border-radius:20px;padding:.1rem .5rem;font-size:.75rem}
.foot{padding-block:1.35rem;border-top:1px solid #ddd6cf;font-size:.9rem}.foot section{margin:0;padding:0}
#sim{background:#fff3cd;border:1px solid #e0c36a;padding:8px 12px;border-radius:8px;margin-bottom:12px}
#slots button{margin:4px;padding:8px 12px;border:1px solid #62574f;background:#fff;border-radius:8px;cursor:pointer}
#slots button.on{background:#24201e;color:#fff}
input,select{padding:10px;border:1px solid #cdbfae;border-radius:8px;font-size:1rem;max-width:100%;margin:4px 0}
#msg{margin-top:12px;font-weight:600}
@media(max-width:680px){.hero{grid-template-columns:1fr;padding-block:1.65rem;gap:1.2rem}.wrap{width:calc(100% - 2rem)}.top{align-items:flex-start;flex-direction:column;gap:.45rem}.visual{max-height:21rem}.hero h1{max-width:none}.top nav{gap:.45rem .9rem}}
@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}}
"""
