import os
import time
import threading
import requests
from http.server import HTTPServer, BaseHTTPRequestHandler
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

# --- CONFIGURAZIONE ---
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "INSERISCI_QUI_IL_NUOVO_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "INSERISCI_QUI_CHAT_ID")
ODDS_API_KEY = os.environ.get("ODDS_API_KEY", "INSERISCI_QUI_LA_NUOVA_API_KEY")

SPORTS = (
    # --- BASKET E HOCKEY (SOLO MASCHILE) ---
    "icehockey_nhl",
    "basketball_nba",
    "basketball_euroleague",

    # --- CALCIO: TOP 5 CAMPIONATI EUROPEI ---
    "soccer_italy_serie_a",
    "soccer_epl",
    "soccer_spain_la_liga",
    "soccer_germany_bundesliga",
    "soccer_france_ligue_one",

    # --- CALCIO: SECONDE DIVISIONI EUROPEE ---
    "soccer_italy_serie_b",
    "soccer_efl_champ",
    "soccer_spain_segunda_division",
    "soccer_germany_bundesliga2",
    "soccer_france_ligue_two",

    # --- CALCIO: ALTRI CAMPIONATI EUROPEI ---
    "soccer_netherlands_eredivisie",
    "soccer_portugal_primeira_liga",
    "soccer_belgium_first_div",
    "soccer_turkey_super_league",
    "soccer_spl",  # Premiership Scozzese
    "soccer_greece_super_league",
    "soccer_austria_bundesliga",
    "soccer_switzerland_superleague",
    "soccer_denmark_superliga",
    "soccer_poland_ekstraklasa",

    # --- CALCIO: SUD AMERICA (SOLO CAMPIONATI) ---
    "soccer_brazil_campeonato",
    "soccer_brazil_serie_b",
    "soccer_argentina_primera_division",
    "soccer_chile_campeonato",
    "soccer_colombia_primera_a",
    "soccer_peru_primera_division",

    # --- CALCIO: NORD E CENTRO AMERICA (SOLO CAMPIONATI) ---
    "soccer_usa_mls",
    "soccer_mexico_ligamx",

    # --- CALCIO: ASIA E OCEANIA (SOLO CAMPIONATI) ---
    "soccer_saudi_arabia_pro_league",
    "soccer_japan_j_league",
    "soccer_korea_kleague1",
    "soccer_australia_aleague",
    "soccer_china_superleague",
)

# Mercati: h2h (1X2), spreads (Asian Handicap), totals (Over/Under)
MARKETS = "h2h,spreads,totals"

MIN_DROP_PERCENT = 10.0
MIN_ODDS = 1.50
MAX_ODDS = 2.60
ALERT_WINDOW_MIN = 120         # Minuti massimi prima dell'inizio (2 ore)
ALERT_WINDOW_MAX = 15          # Minuti minimi prima dell'inizio
CHECK_INTERVAL_SECONDS = 1500  # Controllo ogni 25 minuti

# --- STATO IN MEMORIA ---
opening_odds = {}
alerted_matches = set()
sport_events = {s: {} for s in SPORTS}
last_full_scan = {s: 0.0 for s in SPORTS}
active_sports_cache = {"keys": set(SPORTS), "last_check": 0.0}


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Bot attivo")

    def log_message(self, format, *args):
        pass


def run_web_server():
    port = int(os.environ.get("PORT", 10000))
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    server.serve_forever()


def send_telegram(message):
    url = f"https://telegram.org{TELEGRAM_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    try:
        r = requests.post(url, json=payload, timeout=10)
        print("Telegram status:", r.status_code, flush=True)
    except Exception as e:
        print("Errore Telegram:", e, flush=True)


def format_market_label(m_key):
    labels = {
        "h2h": "1X2 / Esito Finale",
        "spreads": "Asian Handicap / Spread",
        "totals": "Over/Under"
    }
    return labels.get(m_key, m_key)


def refresh_active_sports(now_ts):
    # L'endpoint /v4/sports non consuma crediti API e indica quali leghe sono attive
    if (now_ts - active_sports_cache["last_check"]) < 21600:
        return active_sports_cache["keys"]

    url = "https://the-odds-api.com"
    try:
        res = requests.get(url, params={"apiKey": ODDS_API_KEY}, timeout=15)
        if res.status_code == 200:
            active_keys = {item["key"] for item in res.json() if item.get("active")}
            active_sports_cache["keys"] = active_keys
            active_sports_cache["last_check"] = now_ts
            print(f"Aggiornati sport attivi: {len(active_keys)} totali", flush=True)
    except Exception as e:
        print("Errore recupero lista sport attivi:", e, flush=True)

    return active_sports_cache["keys"]


def check_odds():
    now = datetime.now(timezone.utc)
    now_ts = now.timestamp()
    active_keys = refresh_active_sports(now_ts)

    for sport in SPORTS:
        # Salta subito i campionati attualmente non attivi senza consumare crediti
        if sport not in active_keys:
            continue

        # Pulizia eventi passati (iniziati da più di 2 ore)
        old_ids = tuple(eid for eid, ts in sport_events[sport].items() if ts < (now_ts - 7200))
        for eid in old_ids:
            sport_events[sport].pop(eid, None)
            for k in tuple(opening_odds.keys()):
                if k.startswith(f"{eid}_"):
                    opening_odds.pop(k, None)
            for k in tuple(alerted_matches):
                if k.startswith(f"{eid}_"):
                    alerted_matches.discard(k)

        # Risparmio crediti: interroga l'API solo se c'è una partita entro 2.5 ore (9000s)
        # oppure se sono passate almeno 12 ore (43200s) dall'ultima scansione completa
        has_soon = any(0 < (ts - now_ts) <= 9000 for ts in sport_events[sport].values())
        need_opening_scan = (now_ts - last_full_scan[sport]) >= 43200

        if not has_soon and not need_opening_scan:
            continue

        url = f"https://the-odds-api.com{sport}/odds/"
        params = {
            "apiKey": ODDS_API_KEY,
            "regions": "eu",
            "markets": MARKETS,
            "oddsFormat": "decimal"
        }

        try:
            res = requests.get(url, params=params, timeout=15)
        except Exception as e:
            print("Errore connessione:", sport, e, flush=True)
            continue

        if res.status_code != 200:
            last_full_scan[sport] = now_ts
            print("Info/Errore API:", sport, res.status_code, res.text, flush=True)
            continue

        last_full_scan[sport] = now_ts
        remaining = res.headers.get("x-requests-remaining", "?")
        print(f"[{now.strftime('%H:%M')} UTC] {sport} OK | Crediti rimasti: {remaining}", flush=True)

        for event in res.json():
            match_id = event.get("id")
            commence_str = event.get("commence_time", "").replace("Z", "+00:00")
            if not match_id or not commence_str:
                continue

            start_dt = datetime.fromisoformat(commence_str)
            sport_events[sport][match_id] = start_dt.timestamp()
            minutes_to_start = (start_dt - now).total_seconds() / 60.0

            if minutes_to_start < 0:
                continue

            bookmakers = event.get("bookmakers")
            if not bookmakers or not isinstance(bookmakers, list):
                continue

            # Cerca Pinnacle come riferimento principale, altrimenti prende il primo disponibile
            target_bm = next((b for b in bookmakers if b.get("key") == "pinnacle"), bookmakers[0])

            for market in target_bm.get("markets", ()):
                m_key = market.get("key", "")
                m_label = format_market_label(m_key)

                for outcome in market.get("outcomes", ()):
                    point = outcome.get("point", "")
                    outcome_name = outcome.get("name", "")
                    key = f"{match_id}_{m_key}_{outcome_name}_{point}"

                    current_price = float(outcome.get("price", 0))
                    if current_price <= 0:
                        continue

                    if key not in opening_odds:
                        opening_odds[key] = current_price
                        continue

                    open_price = float(opening_odds[key])
                    if open_price <= 0:
                        continue

                    drop_pct = ((open_price - current_price) / open_price) * 100.0

                    if ALERT_WINDOW_MAX <= minutes_to_start <= ALERT_WINDOW_MIN:
                        if (
                            drop_pct >= MIN_DROP_PERCENT
                            and MIN_ODDS <= current_price <= MAX_ODDS
                            and key not in alerted_matches
                        ):
                            alerted_matches.add(key)
                            ora_locale = start_dt.astimezone(ZoneInfo("Europe/Rome")).strftime("%H:%M")
                            point_str = f" ({point})" if point != "" else ""

                            msg = (
                                f"🚨 <b>DROPPING ODDS (-{drop_pct:.1f}%)</b>\n\n"
                                f"🏆 <b>{event.get('sport_title', '')}</b>\n"
                                f"⚔️ {event.get('home_team', '')} vs {event.get('away_team', '')}\n"
                                f"📊 Mercato: <b>{m_label}</b>\n"
                                f"🎯 Esito: <b>{outcome_name}{point_str}</b>\n"
                                f"📉 Quota ({target_bm.get('title', '')}): <b>{open_price:.2f} ➔ {current_price:.2f}</b>\n"
                                f"⏱ Inizio tra <b>{int(minutes_to_start)} min</b> (ore {ora_locale})"
                            )
                            send_telegram(msg)


if __name__ == "__main__":
    threading.Thread(target=run_web_server, daemon=True).start()
    print("Avvio bot Dropping Odds (Solo Campionati Maschili)...", flush=True)
    send_telegram(f"✅ <b>Bot Dropping Odds avviato ({len(SPORTS)} campionati monitorati)!</b>")

    while True:
        try:
            check_odds()
        except Exception as e:
            print("Errore imprevisto:", e, flush=True)
        time.sleep(CHECK_INTERVAL_SECONDS)
