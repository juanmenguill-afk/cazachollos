"""Prueba sin conexión: python tests/test_parser.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bot"))
from main import parse_feed, analyse, parse_price  # noqa: E402

CFG = {"min_discount_pct": 80, "max_price_eur": 1.0, "require_strong_signal": True,
       "include_keywords": [], "exclude_keywords": []}

SAMPLE = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:pepper="http://www.pepper.com/rss">
<channel>
 <item><title>Error precio silla gaming Trust GXT 704 por 11,99€</title>
  <link>https://ejemplo/1</link><guid>1</guid>
  <description>&lt;p&gt;Antes 109,90€ en Alcampo&lt;/p&gt;</description>
  <pepper:merchant name="Alcampo" price="11,99€"/></item>
 <item><title>GRATIS juego para PS5</title><link>https://ejemplo/2</link><guid>2</guid>
  <description>Descarga gratuita</description></item>
 <item><title>Bombilla LED E14 a 0,42€</title><link>https://ejemplo/3</link><guid>3</guid>
  <description>Sin más info</description><pepper:merchant name="Amazon" price="0,42€"/></item>
 <item><title>Frigorífico Hisense 401€ (-38%)</title><link>https://ejemplo/4</link><guid>4</guid>
  <description>PVPR 649€</description><pepper:merchant name="MediaMarkt" price="401€"/></item>
 <item><title>TV 65" por 1.299,00€ en vez de 6.999,00€</title><link>https://ejemplo/5</link><guid>5</guid>
  <description></description></item>
</channel></rss>"""

assert parse_price("1.299,90") == 1299.9
assert parse_price("0,42€") == 0.42
assert parse_price("12.5") == 12.5

items = parse_feed(SAMPLE.encode(), "test")
res = {it["guid"]: analyse(it, CFG) for it in items}

assert res["1"][1]["discount"] == 89 and any("Posible error" in r for r in res["1"][0]), res["1"]
assert "🆓 GRATIS" in res["2"][0], res["2"]
assert res["3"][0] == [], res["3"]          # casi 0 € sin más señal -> ignorado (filtra ruido)
assert res["4"][0] == [], res["4"]          # -38% -> no avisa
assert res["5"][1]["discount"] == 81 and res["5"][0], res["5"]

for k, (r, info) in res.items():
    print(k, r, info)
print("OK: todas las pruebas pasan")
