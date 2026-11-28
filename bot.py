import os
import json
import time
import threading
import requests
from http.server import HTTPServer, BaseHTTPRequestHandler
from datetime import datetime, timezone, timedelta

# ==========================================
# 1. CONFIGURAZIONE COMPLETA
# ==========================================
TELEGRAM_TOKEN = "9151987544:AAELBtXt-TybnuUuNOpJ2Ntbd9wLovvZU1M"
TELEGRAM_CHAT_ID = "508664279"
ODDS_API_KEY = "b66e1ede172dbe46b422d5df5a1b565e"

SPORTS = [
    "icehockey_nhl",
    "basketball_nba",
    "basketball_euroleague"
]

MIN_DROP_PERCENT = 12.0
MIN_ODDS = 1.50
MAX_ODDS = 2.60
ALERT_WINDOW_MIN = 55
ALERT_WINDOW_MAX = 15

CHECK_INTERVAL_SECONDS = 2400  # 40 minuti
DATA_FILE = "odds_data.json"


# ==========================================
# MICRO-SERVER PER RENDER (MANTIENE ATTIVO IL SERVIZIO)
# ==========================================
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


# ==========================================
# 2. GESTIONE MEMORIA SU FILE
# ==========================================
def load_data():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"opening_odds": {}, "alerted_matches": [], "event_times": {}}


def save_data(data):
    now_ts = datetime.now(timezone.utc).timestamp()
    valid_events = {
        eid: ts for eid, ts in data.get("event_times", {}).items()
        if ts > (now_ts - 10800)
    }
    data["event_times"] = valid_events
    data["opening_odds"] = {
        k: v for k, v in data["opening_odds"].items()
        if k.split("_")[0] in valid_events
    }
    data["alerted_matches"] = [
        k for k in data["alerted_matches"]
        if k.split("_")[0] in valid_events
    ]
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


# ==========================================
# 3. FUNZIONI TELEGRAM E CONTROLLO QUOTE
# ==========================================
def send_telegram(message):
    url = f"https://telegram.org{TELEGRAM_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    try:
        requests.post(url, json=payload, timeout=10)
    except Exception as e:
        print(f"Errore Telegram: {e}")


def format_rome_time(iso_str):
    dt_utc = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    dt_rome = dt_utc + timedelta(hours=1)
    return dt_rome.strftime("%H:%M")


def check_odds():
    data = load_data()
    opening_odds = data["opening_odds"]
    alerted_matches = set(data["alerted_matches"])
    event_times = data.get("event_times", {})

    now = datetime.now(timezone.utc)
    now_ts = now.timestamp()

    has_upcoming_soon = any(
        0 < (ts - now_ts) <= 36000 for ts in event_times.values()
    )
    if event_times and not has_upcoming_soon and now.hour % 6 != 0:
        print(f"[{now.strftime('%H:%M')} UTC] Nessun match nelle prossime 10h.")
        return

    for sport in SPORTS:
        url = f"https://the-odds-api.com{sport}/odds/"
        params = {
            "apiKey": ODDS_API_KEY,
            "regions": "eu",
            "markets": "spreads,totals",
            "oddsFormat": "decimal"
        }

        try:
            res = requests.get(url, params=params, timeout=15)
        except Exception as e:
            print(f"Errore connessione API per {sport}: {e}")
            continue

        if res.status_code != 200:
            print(f"Errore API ({res.status_code}) per {sport}: {res.text}")
            continue

        remaining = res.headers.get("x-requests-remaining", "?")
        print(f"[{now.strftime('%H:%M')} UTC] {sport} OK | Crediti rimasti: {remaining}")

        for event in res.json():
            match_id = event["id"]
            start_dt = datetime.fromisoformat(event["commence_time"].replace("Z", "+00:00"))
            event_times[match_id] = start_dt.timestamp()
            minutes_to_start = (start_dt - now).total_seconds() / 60.0

            if minutes_to_start < 0:
                continue

            bookmakers = event.get("bookmakers", [])
            if not bookmakers:
                continue

            target_bm = next(
                (b for b in bookmakers if b["key"] == "pinnacle"),
                bookmakers[0]
            )

            for market in target_bm.get("markets", []):
                m_key = market["key"]
                m_label = "Asian Handicap / Spread" if m_key == "spreads" else "Over/Under"

                for outcome in market.get("outcomes", []):
                    point = outcome.get("point", "")
                    key = f"{match_id}_{m_key}_{outcome['name']}_{point}"
                    current_price = float(outcome["price"])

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
                            ora_locale = format_rome_time(event["commence_time"])
                            point_str = f" ({point})" if point != "" else ""

                            msg = (
                                f"🚨 <b>DROPPING ODDS (-{drop_pct:.1f}%)</b>\n\n"
                                f"🏆 <b>{event['sport_title']}</b>\n"
                                f"⚔️ {event['home_team']} vs {event['away_team']}\n"
                                f"📊 Mercato: <b>{m_label}</b>\n"
                                f"🎯 Esito: <b>{outcome['name']}{point_str}</b>\n"
                                f"📉 Quota ({target_bm['title']}): <b>{open_price:.2f} ➔ {current_price:.2f}</b>\n"
                                f"⏱ Inizio tra <b>{int(minutes_to_start)} min</b> (ore {ora_locale})"
                            )
                            send_telegram(msg)

    data["opening_odds"] = opening_odds
    data["alerted_matches"] = list(alerted_matches)
    data["event_times"] = event_times
    save_data(data)


if __name__ == "__main__":
    threading.Thread(target=run_web_server, daemon=True).start()
    print("Avvio bot Dropping Odds...")
    send_telegram("✅ <b>Bot Dropping Odds avviato su Render!</b>\nMonitoraggio attivo su NHL, NBA ed Eurolega.")

    while True:
        try:
            check_odds()
        except Exception as e:
            print(f"Errore imprevisto: {e}")
        time.sleep(CHECK_INTERVAL_SECONDS)
