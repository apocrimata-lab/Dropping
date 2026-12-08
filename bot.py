import os

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "9151987544:AAELBtXt-TybnuUuNOpJ2Ntbd9wLovvZU1M")
TELEGRAM_CHAT_ID = str(os.environ.get("TELEGRAM_CHAT_ID", "508664279"))
ODDS_API_KEY = os.environ.get("ODDS_API_KEY", "b66e1ede172dbe46b422d5df5a1b565e")

SPORT_GROUPS = {
    "hockey": {
        "label": "🏒 Hockey (NHL)",
        "sports": ("icehockey_nhl",),
    },
    "basket": {
        "label": "🏀 Basket (NBA / Eurolega)",
        "sports": ("basketball_nba", "basketball_euroleague"),
    },
    "calcio": {
        "label": "⚽ Calcio (33 Campionati)",
        "sports": (
            "soccer_italy_serie_a",
            "soccer_epl",
            "soccer_spain_la_liga",
            "soccer_germany_bundesliga",
            "soccer_france_ligue_one",
            "soccer_italy_serie_b",
            "soccer_efl_champ",
            "soccer_spain_segunda_division",
            "soccer_germany_bundesliga2",
            "soccer_france_ligue_two",
            "soccer_netherlands_eredivisie",
            "soccer_portugal_primeira_liga",
            "soccer_belgium_first_div",
            "soccer_turkey_super_league",
            "soccer_spl",
            "soccer_greece_super_league",
            "soccer_austria_bundesliga",
            "soccer_switzerland_superleague",
            "soccer_denmark_superliga",
            "soccer_poland_ekstraklasa",
            "soccer_brazil_campeonato",
            "soccer_brazil_serie_b",
            "soccer_argentina_primera_division",
            "soccer_chile_campeonato",
            "soccer_colombia_primera_a",
            "soccer_peru_primera_division",
            "soccer_usa_mls",
            "soccer_mexico_ligamx",
            "soccer_saudi_arabia_pro_league",
            "soccer_japan_j_league",
            "soccer_korea_kleague1",
            "soccer_australia_aleague",
            "soccer_china_superleague",
        ),
    },
}

ALL_SPORTS = tuple(s for grp in SPORT_GROUPS.values() for s in grp["sports"])

# Categorie attive all'avvio
enabled_groups = {"hockey": True, "basket": True, "calcio": True}

# Parametri quote e tempi
MARKETS = "h2h,spreads,totals"
MIN_DROP_PERCENT = 10.0
MIN_ODDS = 1.50
MAX_ODDS = 2.60
ALERT_WINDOW_MIN = 120
ALERT_WINDOW_MAX = 15
CHECK_INTERVAL_SECONDS = 1500
import time
import requests
from config import TELEGRAM_TOKEN, TELEGRAM_CHAT_ID, SPORT_GROUPS, enabled_groups


def build_sport_keyboard():
    buttons = []
    for key, info in SPORT_GROUPS.items():
        status = "✅ ON" if enabled_groups.get(key, False) else "❌ OFF"
        buttons.append([{"text": f"{info['label']} — {status}", "callback_data": f"toggle_{key}"}])
    buttons.append([
        {"text": "🟢 Attiva Tutti", "callback_data": "all_on"},
        {"text": "🔴 Spegni Tutti", "callback_data": "all_off"},
    ])
    return {"inline_keyboard": buttons}


def send_telegram(message, reply_markup=None):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        print("ERRORE: TELEGRAM_TOKEN o TELEGRAM_CHAT_ID mancanti!", flush=True)
        return
    url = f"https://telegram.org{TELEGRAM_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        r = requests.post(url, json=payload, timeout=10)
        print("Telegram status:", r.status_code, r.text if r.status_code != 200 else "OK", flush=True)
    except Exception as e:
        print("Errore Telegram:", e, flush=True)


def edit_telegram_keyboard(chat_id, message_id):
    url = f"https://telegram.org{TELEGRAM_TOKEN}/editMessageReplyMarkup"
    payload = {
        "chat_id": chat_id,
        "message_id": message_id,
        "reply_markup": build_sport_keyboard(),
    }
    try:
        requests.post(url, json=payload, timeout=10)
    except Exception as e:
        print("Errore aggiornamento tastiera:", e, flush=True)


def telegram_listener():
    offset = 0
    base_url = f"https://telegram.org{TELEGRAM_TOKEN}"

    while True:
        try:
            res = requests.get(
                f"{base_url}/getUpdates",
                params={"offset": offset, "timeout": 30},
                timeout=35,
            )
            if res.status_code != 200:
                time.sleep(5)
                continue

            for update in res.json().get("result", []):
                offset = update["update_id"] + 1

                if "message" in update:
                    msg = update["message"]
                    chat_id = str(msg.get("chat", {}).get("id", ""))
                    if chat_id != TELEGRAM_CHAT_ID:
                        continue

                    text = msg.get("text", "").strip().lower()
                    if text in ("/start", "/sport", "/menu", "/stato"):
                        send_telegram(
                            "⚙️ <b>Seleziona gli sport da monitorare:</b>\n"
                            "<i>Gli sport su OFF non consumano crediti API.</i>",
                            reply_markup=build_sport_keyboard(),
                        )

                elif "callback_query" in update:
                    cb = update["callback_query"]
                    chat_id = str(cb.get("message", {}).get("chat", {}).get("id", ""))
                    if chat_id != TELEGRAM_CHAT_ID:
                        continue

                    data = cb.get("data", "")
                    msg_id = cb["message"]["message_id"]

                    if data.startswith("toggle_"):
                        grp_key = data.replace("toggle_", "")
                        if grp_key in enabled_groups:
                            enabled_groups[grp_key] = not enabled_groups[grp_key]
                    elif data == "all_on":
                        for k in enabled_groups:
                            enabled_groups[k] = True
                    elif data == "all_off":
                        for k in enabled_groups:
                            enabled_groups[k] = False

                    requests.post(
                        f"{base_url}/answerCallbackQuery",
                        json={"callback_query_id": cb["id"], "text": "Impostazioni aggiornate!"},
                        timeout=5,
                    )
                    edit_telegram_keyboard(chat_id, msg_id)
import os
import time
import threading
import requests
from http.server import HTTPServer, BaseHTTPRequestHandler
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from config import (
    ODDS_API_KEY,
    SPORT_GROUPS,
    ALL_SPORTS,
    enabled_groups,
    MARKETS,
    MIN_DROP_PERCENT,
    MIN_ODDS,
    MAX_ODDS,
    ALERT_WINDOW_MIN,
    ALERT_WINDOW_MAX,
    CHECK_INTERVAL_SECONDS,
)
from telegram_bot import send_telegram, build_sport_keyboard, telegram_listener

opening_odds = {}
alerted_matches = set()
sport_events = {s: {} for s in ALL_SPORTS}
last_full_scan = {s: 0.0 for s in ALL_SPORTS}
active_sports_cache = {"keys": set(ALL_SPORTS), "last_check": 0.0}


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


def format_market_label(m_key):
    labels = {
        "h2h": "1X2 / Esito Finale",
        "spreads": "Asian Handicap / Spread",
        "totals": "Over/Under",
    }
    return labels.get(m_key, m_key)


def refresh_active_sports(now_ts):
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


def get_selected_sports():
    selected = []
    for grp_key, is_on in enabled_groups.items():
        if is_on:
            selected.extend(SPORT_GROUPS[grp_key]["sports"])
    return selected


def check_odds():
    if not ODDS_API_KEY:
        return

    selected_sports = get_selected_sports()
    if not selected_sports:
        print("Nessuno sport selezionato, salto controllo.", flush=True)
        return

    now = datetime.now(timezone.utc)
    now_ts = now.timestamp()
    active_keys = refresh_active_sports(now_ts)

    for sport in selected_sports:
        if sport not in active_keys:
            continue

        old_ids = tuple(eid for eid, ts in sport_events[sport].items() if ts < (now_ts - 7200))
        for eid in old_ids:
            sport_events[sport].pop(eid, None)
            for k in tuple(opening_odds.keys()):
                if k.startswith(f"{eid}_"):
                    opening_odds.pop(k, None)
            for k in tuple(alerted_matches):
                if k.startswith(f"{eid}_"):
                    alerted_matches.discard(k)

        has_soon = any(0 < (ts - now_ts) <= 9000 for ts in sport_events[sport].values())
        need_opening_scan = (now_ts - last_full_scan[sport]) >= 43200

        if not has_soon and not need_opening_scan:
            continue

        url = f"https://the-odds-api.com{sport}/odds/"
        params = {
            "apiKey": ODDS_API_KEY,
            "regions": "eu",
            "markets": MARKETS,
            "oddsFormat": "decimal",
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
    threading.Thread(target=telegram_listener, daemon=True).start()

    print("Avvio bot Dropping Odds con menu interattivo...", flush=True)
    send_telegram(
        "✅ <b>Bot Dropping Odds avviato!</b>\n\n"
        "Usa i pulsanti qui sotto (o scrivi <code>/sport</code>) per attivare o disattivare gli sport:",
        reply_markup=build_sport_keyboard(),
    )

    while True:
        try:
            check_odds()
        except Exception as e:
            print("Errore imprevisto:", e, flush=True)
        time.sleep(CHECK_INTERVAL_SECONDS)

        except Exception as e:
            print("Errore listener Telegram:", e, flush=True)
            time.sleep(5)
