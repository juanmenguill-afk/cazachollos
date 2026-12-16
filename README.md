# 🛒 Cazachollos

Bot gratuito que cada 10 minutos revisa feeds RSS de chollos y te avisa por **Telegram** cuando encuentra:

- 🆓 productos **gratis** o a 0 €
- 📉 descuentos de **80 % o más**
- ⚠️ publicaciones marcadas como **"error de precio"** (si además cumplen lo anterior)

Corre en **GitHub Actions** (gratis en repos públicos y con 2.000 min/mes en privados). No necesita servidor ni instalar nada.

---

## 1. Crea el bot de Telegram (2 min)

1. En Telegram habla con **@BotFather** → `/newbot` → ponle nombre.
   Te dará un **token** tipo `123456:ABC-xyz...`.
2. Escribe cualquier cosa a tu bot nuevo (pulsa *Iniciar*).
3. Abre en el navegador:
   `https://api.telegram.org/bot<TU_TOKEN>/getUpdates`
   y busca `"chat":{"id": 123456789` → ese número es tu **chat_id**.
   *(Para un grupo o canal: añade el bot como admin; el id empieza por `-100...`).*

## 2. Sube el proyecto a GitHub

```bash
git init
git add .
git commit -m "Cazachollos"
git branch -M main
git remote add origin https://github.com/TU_USUARIO/cazachollos.git
git push -u origin main
```

## 3. Añade los secretos

En el repo: **Settings → Secrets and variables → Actions → New repository secret**

| Nombre | Valor |
|---|---|
| `TELEGRAM_TOKEN` | el token de BotFather |
| `TELEGRAM_CHAT_ID` | tu chat_id |

## 4. Actívalo

**Actions → Cazachollos → Run workflow**. Mira el log:
- `[Chollometro · Nuevos] 30 items` → funciona.
- `ERROR leyendo ...` → esa URL de feed no es válida; cámbiala en `config.json`.

La **primera ejecución no envía avisos** (solo memoriza lo que ya hay, para no inundarte). Desde la segunda, solo te llegan chollos nuevos.

---

## ⚙️ Configuración (`config.json`)

| Clave | Qué hace |
|---|---|
| `min_discount_pct` | Descuento mínimo para avisar (80) |
| `max_price_eur` | Por debajo de esto se considera "casi 0 €" (1.0) |
| `require_strong_signal` | Si `true`, un precio bajo solo no basta: necesita además descuento ≥ umbral, "gratis" o "error de precio". Ponlo a `false` si quieres todo lo que valga < 1 € |
| `include_keywords` | Si tiene palabras, solo avisa si el chollo contiene alguna (`["ps5", "iphone", "lego"]`) |
| `exclude_keywords` | Descarta chollos con estas palabras |
| `feeds` | Lista de feeds RSS. Añade los que quieras (cualquier RSS/Atom sirve) |

### Más feeds
Chollometro tiene RSS por categoría y por tienda. Busca el icono RSS en la web o prueba URLs del tipo `https://www.chollometro.com/rss/...`.
Otras comunidades con RSS también valen (chollo.es, blogs de ofertas, subreddits: `https://www.reddit.com/r/NOMBRE/new/.rss`).

## 🧪 Probar en tu ordenador

```bash
python tests/test_parser.py      # pruebas sin internet
DRY_RUN=1 python bot/main.py     # lee los feeds e imprime avisos sin mandarlos
```

## Cómo funciona

```
cada 10 min ─▶ GitHub Actions ─▶ bot/main.py
                                   ├─ descarga los feeds RSS
                                   ├─ salta los ya vistos (data/seen.json)
                                   ├─ calcula precio / precio anterior / % descuento
                                   ├─ ¿gratis, ≥80 % o error de precio? ─▶ Telegram
                                   └─ guarda seen.json en el repo
```

## ⚠️ A tener en cuenta

- **GitHub retrasa los cron** a veces 5-15 min en horas punta. Para avisos más rápidos, ejecuta `bot/main.py` en bucle en una Raspberry Pi o un VPS barato (`while true; do python bot/main.py; sleep 120; done`).
- **No scrapees las tiendas directamente** (MediaMarkt, Carrefour…): bloquean bots (errores 403) y suele ir contra sus condiciones. Los feeds de comunidades son la vía limpia.
- En repos **inactivos 60 días**, GitHub desactiva los cron. El commit de `seen.json` lo mantiene activo, pero si lo pausa, reactívalo en Actions.
- Un error de precio evidente **puede ser anulado por la tienda**: lo normal es que te devuelvan el dinero.
