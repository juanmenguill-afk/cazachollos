#!/usr/bin/env python3
"""
Cazachollos: lee feeds RSS de comunidades de chollos y avisa por Telegram
cuando detecta productos gratis, a ~0 € o con un descuento >= al umbral.

Solo usa la librería estándar de Python (no hay que instalar nada).
"""
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"
SEEN_PATH = ROOT / "data" / "seen.json"
FEEDS_PATH = ROOT / "data" / "feeds.json"
MAX_SEEN = 5000  # cuántos IDs recordamos para no repetir avisos

USER_AGENT = "Mozilla/5.0 (compatible; cazachollos-bot/1.0; +https://github.com)"

# ---------------------------------------------------------------- utilidades

PRICE_RE = re.compile(r"(\d{1,3}(?:[.\s]\d{3})+(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?)\s?(?:€|eur\b|euros?\b)", re.I)
# Solo cuenta como descuento "-85%" o "85% dto/descuento/rebaja/off",
# nunca cosas como "100% algodón" o "20% más de capacidad".
PERCENT_RE = re.compile(
    r"(?:(?<![\w%])-\s?|(?<![\d,.])(?=\d{1,3}\s?%\s?(?:de\s+)?(?:dto|descuento|rebaja|off)\b))(\d{1,3})\s?%",
    re.I,
)
# Estilo blog: "rebajado un 80%", "con un 75% de descuento", "ahorra 85%".
# Se ignora "hasta un 80%" (suele ser una campaña genérica, no un producto).
WORD_PERCENT_RE = re.compile(
    r"(?:rebaj\w*|descuento|ahorra\w*|baja\w*|con)\s+(?:de\s+|del\s+)?(?:un\s+|el\s+)?(\d{1,3})\s?%(?!\s*(?:de\s+)?(?:algod|lana|poli|piel|cuero|natural|org))",
    re.I,
)
_AMT = r"(\d{1,3}(?:[.\s]\d{3})+(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?)\s?(?:€|eur\b|euros?\b)"
# Cantidades que son un AHORRO, no un precio: "5,60€ menos", "10€ de descuento",
# "ahorra 10€", "rebaja de 20€", "cupón de 5€", "-10€"...
SAVE_AFTER_RE = re.compile(_AMT + r"\s*(?:menos|de\s+descuento|de\s+ahorro|de\s+rebaja|m[aá]s\s+barat[oa]|off\b|de\s+dto)", re.I)
SAVE_BEFORE_RE = re.compile(
    r"(?:ahorr\w*|rebaja\s+de|descuento\s+de|dto\.?\s+de|cup[oó]n\s+de|c[oó]digo\s+de|(?<![\d,.\w])-)\s*(?:de\s+)?" + _AMT,
    re.I,
)
# "de 59,99€ a 39,99€" → antes 59,99
FROM_TO_RE = re.compile(r"\bde\s+" + _AMT + r"\s+a\s+" + _AMT, re.I)
HASTA_RE = re.compile(r"hasta\s+(?:un\s+|el\s+)?-?\s?\d{1,3}\s?%", re.I)
PREVIOUS_RE = re.compile(
    r"(?:antes|pvpr?|precio (?:original|habitual|anterior)|en vez de|en lugar de|era de|baja de)\D{0,12}"
    r"(\d{1,3}(?:[.\s]\d{3})+(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?)\s?€",
    re.I,
)
# "gratis" sí, pero no "envío gratis"
FREE_RE = re.compile(r"(?<!env[ií]o )\b(gratis|gratuito|gratuita)\b|(?<![\d,.])\b0(?:,00)?\s?€", re.I)
SHIPPING_FREE_RE = re.compile(
    r"(?:env[ií]os?|gastos\s+de\s+env[ií]o|recogidas?(?:\s+en\s+tienda)?|devoluci[oó]n(?:es)?|entrega|"
    r"instalaci[oó]n|montaje|prueba|suscripci[oó]n|registro|portes)\s+(?:es\s+|son\s+)?(?:gratis|gratuit[oa]s?)",
    re.I,
)
ERROR_RE = re.compile(r"(?:error|fallo)\s+(?:de\s+|en\s+el\s+)?precio|price\s+error|precio\s+err[oó]neo", re.I)


def parse_price(text: str):
    """'1.299,90' -> 1299.9 ; '0,42' -> 0.42 ; '12.5' -> 12.5"""
    if text is None:
        return None
    t = str(text).strip().replace("€", "").replace(" ", " ").strip()
    t = t.replace(" ", "")
    if not t:
        return None
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", t):
        t = t.replace(".", "")
    try:
        return float(t)
    except ValueError:
        return None


def strip_html(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def fetch(url: str, timeout: int = 20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/xml, text/xml, */*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


# ------------------------------------------------------------- lectura de RSS

def parse_feed(xml_bytes: bytes, source: str):
    """Devuelve una lista de dicts con los items del feed (RSS 2.0 o Atom)."""
    root = ET.fromstring(xml_bytes)
    items = []
    # RSS 2.0
    for it in root.iter("item"):
        d = {"source": source, "title": "", "link": "", "guid": "", "description": "", "merchant": "", "feed_price": None}
        for child in it:
            tag = child.tag.split("}")[-1].lower()
            if tag == "title":
                d["title"] = (child.text or "").strip()
            elif tag == "link":
                d["link"] = (child.text or "").strip()
            elif tag == "guid":
                d["guid"] = (child.text or "").strip()
            elif tag in ("description", "encoded"):
                d["description"] += " " + strip_html(child.text or "")
            elif tag == "merchant":  # <pepper:merchant name="Amazon" price="12,99€"/>
                d["merchant"] = child.attrib.get("name", "")
                d["feed_price"] = parse_price(child.attrib.get("price"))
        items.append(d)
    # Atom
    if not items:
        ns = "{http://www.w3.org/2005/Atom}"
        for e in root.iter(f"{ns}entry"):
            link_el = e.find(f"{ns}link")
            items.append({
                "source": source,
                "title": (e.findtext(f"{ns}title") or "").strip(),
                "link": link_el.attrib.get("href", "") if link_el is not None else "",
                "guid": (e.findtext(f"{ns}id") or "").strip(),
                "description": strip_html(e.findtext(f"{ns}summary") or e.findtext(f"{ns}content") or ""),
                "merchant": "",
                "feed_price": None,
            })
    for d in items:
        d["id"] = d["guid"] or d["link"] or d["title"]
    return items


# ------------------------------------------------------------------ análisis

HISTORIC_RE = re.compile(r"m[ií]nimo\s+hist[oó]rico|precio\s+m[ií]nimo|m[aá]s\s+barato\s+que\s+nunca|nunca\s+(?:ha\s+)?estado\s+tan\s+barat", re.I)


def watch_matches(w: dict, title: str, price, discount, text: str = "") -> bool:
    """¿Este chollo es de algo de tu lista y cumple tus condiciones?"""
    low = title.lower()
    if not any(re.search(r"\b" + re.escape(k.lower()), low) for k in w.get("keywords", [])):
        return False
    if any(re.search(r"\b" + re.escape(k.lower()), low) for k in w.get("exclude", [])):
        return False
    if w.get("historic_low") and HISTORIC_RE.search(text or title):
        return True  # "mínimo histórico": buena señal aunque no sepamos el %
    min_d, max_p = w.get("min_discount"), w.get("max_price")
    if min_d is None and max_p is None:
        return not w.get("historic_low")  # sin condiciones: cualquier oferta de esto
    if min_d is not None and discount is not None and discount >= min_d:
        return True
    if max_p is not None and price is not None and price <= max_p:
        return True
    return False


def analyse(item: dict, cfg: dict):
    """Calcula precio, precio anterior y descuento. Devuelve (motivos, info)."""
    title = item["title"]
    desc = item["description"][:1500]
    text = f"{title} {desc}"

    # 1) Separa las cantidades de ahorro ("5,60€ menos") de los precios de verdad
    savings = [parse_price(m.group(1)) for m in SAVE_AFTER_RE.finditer(title)]
    savings += [parse_price(m.group(1)) for m in SAVE_BEFORE_RE.finditer(title)]
    savings = [s for s in savings if s]
    title_prices_only = SAVE_BEFORE_RE.sub(" ", SAVE_AFTER_RE.sub(" ", title))
    prices_title = [p for p in (parse_price(m) for m in PRICE_RE.findall(title_prices_only)) if p is not None]

    previous = None
    ft = FROM_TO_RE.search(title_prices_only)
    if ft:
        a, b = parse_price(ft.group(1)), parse_price(ft.group(2))
        if a and b is not None and a > b:
            previous = a
            prices_title = [b] + prices_title

    # 2) Precio actual: el que da la tienda en el feed o, si no, el del título
    price = item["feed_price"]
    if price is None and prices_title:
        price = prices_title[0] if ft else min(prices_title)

    # 3) Precio anterior: "antes X€", "PVP X€", "en vez de X€"... o precio + ahorro
    if previous is None:
        m = PREVIOUS_RE.search(SAVE_BEFORE_RE.sub(" ", SAVE_AFTER_RE.sub(" ", text)))
        if m:
            previous = parse_price(m.group(1))
    if previous is None and price is not None and savings:
        previous = round(price + max(savings), 2)

    discount = None
    if price is not None and previous and previous > price:
        discount = round((1 - price / previous) * 100)
    # "hasta un 90%" = campaña genérica: no cuenta como descuento del producto
    title_pct = HASTA_RE.sub(" ", title)
    percents = [int(p) for p in PERCENT_RE.findall(title_pct) + WORD_PERCENT_RE.findall(title_pct) if 0 < int(p) <= 100]
    if percents:
        discount = max(discount or 0, max(percents))

    # Quita frases tipo "envío gratis", "recogida en tienda gratuita",
    # "devolución gratuita"... que no significan que el producto sea gratis.
    title_free = SHIPPING_FREE_RE.sub(" ", title)
    # Si el feed da un precio real mayor que 0, el producto NO es gratis.
    looks_free = bool(FREE_RE.search(title_free)) and (item["feed_price"] is None or item["feed_price"] == 0)

    reasons = []
    if looks_free or (price is not None and price == 0):
        reasons.append("🆓 GRATIS")
    elif price is not None and price <= cfg["max_price_eur"]:
        reasons.append(f"🪙 Precio casi 0 ({price:.2f} €)")
    if discount is not None and discount >= cfg["min_discount_pct"]:
        reasons.append(f"📉 -{discount}%")
    if ERROR_RE.search(text):
        reasons.append("⚠️ Posible error de precio")
    for w in cfg.get("watchlist", []):
        if watch_matches(w, title, price, discount, text):
            reasons.append(f"🎯 {w['name']}")

    # filtros de palabras
    low = text.lower()
    if any(w.lower() in low for w in cfg.get("exclude_keywords", [])):
        return [], {}
    inc = cfg.get("include_keywords", [])
    if inc and not any(w.lower() in low for w in inc):
        return [], {}
    # "Precio casi 0" solo, sin pista de descuento ni error, suele ser ruido
    # (cupones, muestras, apps). Se puede desactivar en config.
    if cfg.get("require_strong_signal", True) and reasons and all(r.startswith("🪙") for r in reasons):
        return [], {}

    return reasons, {"price": price, "previous": previous, "discount": discount}


# ---------------------------------------------------------------- Telegram

def send_telegram(token: str, chat_id: str, text: str, silent: bool = False):
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    data = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "false",
        "disable_notification": "true" if silent else "false",
    }).encode()
    req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def format_message(item, reasons, info):
    lines = [" · ".join(reasons), f"<b>{html.escape(item['title'])}</b>"]
    p, prev = info.get("price"), info.get("previous")
    if p is not None:
        lines.append(f"Precio: <b>{p:.2f} €</b>" + (f" (antes {prev:.2f} €)" if prev else ""))
    if item.get("merchant"):
        lines.append(f"Tienda: {html.escape(item['merchant'])}")
    lines.append(f"Fuente: {html.escape(item['source'])}")
    lines.append(item["link"])
    return "\n".join(lines)


# -------------------------------------------------------------------- main

def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def main():
    cfg = load_json(CONFIG_PATH, None)
    if cfg is None:
        sys.exit("No encuentro config.json")

    token = os.environ.get("TELEGRAM_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    dry_run = os.environ.get("DRY_RUN") == "1" or not (token and chat_id)
    if dry_run:
        print("[modo prueba] No hay TELEGRAM_TOKEN/TELEGRAM_CHAT_ID: solo imprimo los avisos.")

    seen = load_json(SEEN_PATH, [])
    seen_set = set(seen)
    first_run = not seen
    known_feeds = load_json(FEEDS_PATH, None)  # feeds que ya hemos leído alguna vez
    new_ids, alerts = [], 0

    for feed in cfg["feeds"]:
        name, url = feed["name"], feed["url"]
        try:
            items = parse_feed(fetch(url), name)
            print(f"[{name}] {len(items)} items")
        except Exception as e:  # un feed caído no debe parar al resto
            print(f"[{name}] ERROR leyendo {url}: {e}")
            continue

        # Un feed recién añadido a config.json: la primera vez solo memoriza,
        # para no mandarte de golpe todo lo antiguo que tenga.
        if known_feeds is None:  # migración desde la versión anterior
            new_feed = not any(it["id"] in seen_set for it in items)
        else:
            new_feed = url not in known_feeds
        if new_feed:
            print(f"[{name}] feed nuevo: memorizo sin avisar")
        known_feeds = (known_feeds or []) + ([url] if url not in (known_feeds or []) else [])

        for item in items:
            if item["id"] in seen_set:
                continue
            seen_set.add(item["id"])
            new_ids.append(item["id"])
            reasons, info = analyse(item, cfg)
            if not reasons:
                continue
            # en la primera ejecución no avisamos de lo antiguo (evita spam)
            if (first_run or new_feed) and not cfg.get("alert_on_first_run", False):
                continue
            msg = format_message(item, reasons, info)
            alerts += 1
            # Con sonido: gratis, errores de precio y lo de tu lista. El resto, en silencio.
            urgent = any(r.startswith(("🆓", "⚠️", "🎯")) for r in reasons)
            silent = cfg.get("silent_non_urgent", True) and not urgent
            # Juegos digitales y similares: siempre en silencio
            # (salvo error de precio o algo de tu lista, p. ej. una consola)
            low_t = item["title"].lower()
            if any(re.search(r"\b" + re.escape(k.lower()), low_t) for k in cfg.get("silent_keywords", [])) \
                    and not any(r.startswith(("⚠️", "🎯")) for r in reasons):
                silent = True
            if dry_run:
                print("-" * 60 + ("\n(silencioso)" if silent else "\n(con sonido)") + "\n" + msg)
            else:
                try:
                    send_telegram(token, chat_id, msg, silent=silent)
                    time.sleep(1.1)  # límite de Telegram ~1 msg/s por chat
                except Exception as e:
                    print(f"Error enviando a Telegram: {e}")

    all_seen = (seen + new_ids)[-MAX_SEEN:]
    SEEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    SEEN_PATH.write_text(json.dumps(all_seen, ensure_ascii=False, indent=0), encoding="utf-8")
    FEEDS_PATH.write_text(json.dumps(known_feeds or [], ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Nuevos items: {len(new_ids)} · avisos: {alerts}" + (" (primera ejecución: sin avisos)" if first_run and not cfg.get('alert_on_first_run') else ""))


if __name__ == "__main__":
    main()
