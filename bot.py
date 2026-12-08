import os

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "9151987544:AAELBtXt-TybnuUuNOpJ2Ntbd9wLovvZU1M")
TELEGRAM_CHAT_ID = str(os.environ.get("TELEGRAM_CHAT_ID", "508664279"))
ODDS_API_KEY = os.environ.get("ODDS_API_KEY", "INSERISCI_QUI_NUOVA_API_KEY")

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
            "soccer_italy_serie_a", "soccer_epl", "soccer_spain_la_liga",
            "soccer_germany_bundesliga", "soccer_france_ligue_one",
            "soccer_italy_serie_b", "soccer_efl_champ", "soccer_spain_segunda_division",
            "soccer_germany_bundesliga2", "soccer_france_ligue_two",
            "soccer_netherlands_eredivisie", "soccer_portugal_primeira_liga",
            "soccer_belgium_first_div", "soccer_turkey_super_league", "soccer_spl",
            "soccer_greece_super_league", "soccer_austria_bundesliga",
            "soccer_switzerland_superleague", "soccer_denmark_superliga",
            "soccer_poland_ekstraklasa", "soccer_brazil_campeonato",
            "soccer_brazil_serie_b", "soccer_argentina_primera_division",
            "soccer_chile_campeonato", "soccer_colombia_primera_a",
            "soccer_peru_primera_division", "soccer_usa_mls", "soccer_mexico_ligamx",
            "soccer_saudi_arabia_pro_league", "soccer_japan_j_league",
            "soccer_korea_kleague1", "soccer_australia_aleague",
            "soccer_china_superleague",
        ),
    },
}

ALL_SPORTS = tuple(s for grp in SPORT_GROUPS.values() for s in grp["sports"])
enabled_groups = {"hockey": True, "basket": True, "calcio": True}

MARKETS = "h2h,spreads,totals"
MIN_DROP_PERCENT = 12.0
MIN_ODDS = 1.50
MAX_ODDS = 2.60
ALERT_WINDOW_MIN = 60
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
        print("Telegram status:", r.status_code, flush=True)
    except Exception as e:
        print("Errore Telegram:", e, flush=True)


def edit_telegram_keyboard(chat_id, message_id):
    url = f"https://telegram.org{TELEGRAM_TOKEN}/editMessageReplyMarkup"
    payload = {"chat_id": chat_id, "message_id": message_id, "reply_markup": build_sport_keyboard()}
    try:
        requests.post(url, json=payload, timeout=10)
    except Exception as e:
        print("Errore tastiera:", e, flush=True)


def telegram_listener(pending_bets_ref):
    offset = 0
    base_url = f"https://telegram.org{TELEGRAM_TOKEN}"

    while True:
        try:
            res = requests.get(f"{base_url}/getUpdates", params={"offset": offset, "timeout": 25}, timeout=30)
            if res.status_code != 200:
                time.sleep(5)
                continue

            for update in res.json().get("result", []):
                offset = update["update_id"] + 1

                if "message" in update:
                    msg = update["message"]
                    if str(msg.get("chat", {}).get("id", "")) != TELEGRAM_CHAT_ID:
                        continue
                    if msg.get("text", "").strip().lower() in ("/start", "/sport", "/menu", "/stato"):
                        send_telegram(
                            f"⚙️ <b>Menu Sport e Stato</b>\nPronostici in attesa: <b>{len(pending_bets_ref)}</b>",
                            reply_markup=build_sport_keyboard(),
                        )

                elif "callback_query" in update:
                    cb = update["callback_query"]
                    chat_id = str(cb.get("message", {}).get("chat", {}).get("id", ""))
                    if chat_id != TELEGRAM_CHAT_ID:
                        continue

                    data = cb.get("data", "")
                    if data.startswith("toggle_"):
                        k = data.replace("toggle_", "")
                        if k in enabled_groups:
                            enabled_groups[k] = not enabled_groups[k]
                    elif data == "all_on":
                        for k in enabled_groups:
                            enabled_groups[k] = True
                    elif data == "all_off":
                        for k in enabled_groups:
                            enabled_groups[k] = False

                    requests.post(f"{base_url}/answerCallbackQuery", json={"callback_query_id": cb["id"]}, timeout=5)
                    edit_telegram_keyboard(chat_id, cb["message"]["message_id"])
        except Exception as e:
            print("Errore listener:", e, flush=True)
            time.sleep(5)
import requests
from datetime import datetime, timezone
from config import ODDS_API_KEY
from telegram_bot import send_telegram


def evaluate_bet(bet, home_score, away_score):
    m_key = bet["m_key"]
    outcome = bet["outcome"]
    point = float(bet["point"]) if bet["point"] != "" else 0.0

    if m_key == "totals":
        total = home_score + away_score
        if total == point:
            return "RIMBORSO (PUSH)"
        return "VINTO" if (total > point if outcome == "Over" else total < point) else "PERSO"

    if m_key == "spreads":
        diff = (home_score + point - away_score) if outcome == bet["home_team"] else (away_score + point - home_score)
        if diff == 0:
            return "RIMBORSO (PUSH)"
        return "VINTO" if diff > 0 else "PERSO"

    if m_key == "h2h":
        if outcome == bet["home_team"]:
            return "VINTO" if home_score > away_score else "PERSO"
        if outcome == bet["away_team"]:
            return "VINTO" if away_score > home_score else "PERSO"
        return "VINTO" if home_score == away_score else "PERSO"

    return "NON DETERMINATO"


def check_results(pending_bets):
    if not pending_bets:
        return

    now_ts = datetime.now(timezone.utc).timestamp()
    sports_to_check = {b["sport"] for b in pending_bets if (now_ts - b["start_ts"]) >= 7200}

    for sport in sports_to_check:
        try:
            res = requests.get(
                f"https://the-odds-api.com{sport}/scores/",
                params={"apiKey": ODDS_API_KEY, "daysFrom": 2},
                timeout=15,
            )
            if res.status_code != 200:
                continue
        except Exception:
            continue

        scores_map = {ev["id"]: ev for ev in res.json() if ev.get("completed")}

        for bet in list(pending_bets):
            if bet["sport"] != sport:
                continue
            if (now_ts - bet["start_ts"]) > 172800:
                pending_bets.remove(bet)
                continue

            ev = scores_map.get(bet["match_id"])
            if not ev or not ev.get("scores"):
                continue

            h_sc = next((int(float(s["score"])) for s in ev["scores"] if s.get("name") == bet["home_team"]), None)
            a_sc = next((int(float(s["score"])) for s in ev["scores"] if s.get("name") == bet["away_team"]), None)
            if h_sc is None or a_sc is None:
                continue

            esito = evaluate_bet(bet, h_sc, a_sc)
            pending_bets.remove(bet)

            icona = "✅" if esito == "VINTO" else ("🔄" if "RIMBORSO" in esito else "❌")
            pt = f" ({bet['point']})" if bet["point"] != "" else ""

            send_telegram(
                f"{icona} <b>ESITO PRONOSTICO: {esito}</b>\n\n"
                f"🏆 <b>{bet['sport_title']}</b>\n"
                f"⚔️ {bet['home_team']} vs {bet['away_team']}\n"
                f"🔢 Risultato finale: <b>{h_sc} - {a_sc}</b>\n"
                f"📊 Mercato: <b>{bet['m_label']}</b>\n"
                f"🎯 Giocata: <b>{bet['outcome']}{pt} @ {bet['price']:.2f}</b>"
            )
import os
import time
import threading
import requests
from http.server import HTTPServer, BaseHTTPRequestHandler
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from config import (
    ODDS_API_KEY, SPORT_GROUPS, ALL_SPORTS, enabled_groups,
    MARKETS, MIN_DROP_PERCENT, MIN_ODDS, MAX_ODDS,
    ALERT_WINDOW_MIN, ALERT_WINDOW_MAX, CHECK_INTERVAL_SECONDS,
)
from telegram_bot import send_telegram, build_sport_keyboard, telegram_listener
from results_checker import check_results

opening_odds = {}
alerted_matches = set()
pending_bets = []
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
    HTTPServer(("0.0.0.0", port), HealthHandler).serve_forever()


def refresh_active_sports(now_ts):
    if (now_ts - active_sports_cache["last_check"]) < 21600:
        return active_sports_cache["keys"]
    try:
        res = requests.get("https://the-odds-api.com", params={"apiKey": ODDS_API_KEY}, timeout=15)
        if res.status_code == 200:
            active_sports_cache["keys"] = {item["key"] for item in res.json() if item.get("active")}
            active_sports_cache["last_check"] = now_ts
    except Exception:
        pass
    return active_sports_cache["keys"]


def check_odds():
    if not ODDS_API_KEY or "INSERISCI_QUI" in ODDS_API_KEY:
        print("ERRORE: Inserisci una ODDS_API_KEY valida!", flush=True)
        return

    selected_sports = [s for k, on in enabled_groups.items() if on for s in SPORT_GROUPS[k]["sports"]]
    if not selected_sports:
        return

    now = datetime.now(timezone.utc)
    now_ts = now.timestamp()
    active_keys = refresh_active_sports(now_ts)
    labels = {"h2h": "1X2 / Esito Finale", "spreads": "Asian Handicap / Spread", "totals": "Over/Under"}

    for sport in selected_sports:
        if sport not in active_keys:
            continue

        old_ids = tuple(eid for eid, ts in sport_events[sport].items() if ts < (now_ts - 7200))
        for eid in old_ids:
            sport_events[sport].pop(eid, None)
            for k in tuple(opening_odds):
                if k.startswith(f"{eid}_"):
                    opening_odds.pop(k, None)
            for k in tuple(alerted_matches):
                if k.startswith(f"{eid}_"):
                    alerted_matches.discard(k)

        has_soon = any(0 < (ts - now_ts) <= 9000 for ts in sport_events[sport].values())
        if not has_soon and (now_ts - last_full_scan[sport]) < 43200:
            continue

        try:
            res = requests.get(
                f"https://the-odds-api.com{sport}/odds/",
                params={"apiKey": ODDS_API_KEY, "regions": "eu", "markets": MARKETS, "oddsFormat": "decimal"},
                timeout=15,
            )
        except Exception as e:
            print("Errore connessione:", sport, e, flush=True)
            continue

        last_full_scan[sport] = now_ts
        if res.status_code != 200:
            print("Errore API:", sport, res.status_code, res.text, flush=True)
            continue

        print(f"[{now.strftime('%H:%M')} UTC] {sport} OK | Crediti: {res.headers.get('x-requests-remaining', '?')}", flush=True)

        for event in res.json():
            match_id = event.get("id")
            commence_str = event.get("commence_time", "").replace("Z", "+00:00")
            if not match_id or not commence_str:
                continue

            start_dt = datetime.fromisoformat(commence_str)
            start_ts = start_dt.timestamp()
            sport_events[sport][match_id] = start_ts
            mins = (start_dt - now).total_seconds() / 60.0
            if mins < 0:
                continue

            bms = event.get("bookmakers")
            if not bms or not isinstance(bms, list):
                continue

            bm = next((b for b in bms if b.get("key") == "pinnacle"), bms[0])

            for m in bm.get("markets", ()):
                m_key = m.get("key", "")
                m_label = labels.get(m_key, m_key)

                for out in m.get("outcomes", ()):
                    pt = out.get("point", "")
                    name = out.get("name", "")
                    key = f"{match_id}_{m_key}_{name}_{pt}"
                    curr = float(out.get("price", 0))
                    if curr <= 0:
                        continue

                    if key not in opening_odds:
                        opening_odds[key] = curr
                        continue

                    op = float(opening_odds[key])
                    if op <= 0:
                        continue

                    drop = ((op - curr) / op) * 100.0
                    if ALERT_WINDOW_MAX <= mins <= ALERT_WINDOW_MIN and drop >= MIN_DROP_PERCENT:
                        if MIN_ODDS <= curr <= MAX_ODDS and key not in alerted_matches:
                            alerted_matches.add(key)
                            ora = start_dt.astimezone(ZoneInfo("Europe/Rome")).strftime("%H:%M")
                            pt_str = f" ({pt})" if pt != "" else ""

                            pending_bets.append({
                                "sport": sport, "sport_title": event.get("sport_title", ""),
                                "match_id": match_id, "home_team": event.get("home_team", ""),
                                "away_team": event.get("away_team", ""), "m_key": m_key,
                                "m_label": m_label, "outcome": name, "point": pt,
                                "price": curr, "start_ts": start_ts,
                            })

                            send_telegram(
                                f"🚨 <b>DROPPING ODDS (-{drop:.1f}%)</b>\n\n"
                                f"🏆 <b>{event.get('sport_title', '')}</b>\n"
                                f"⚔️ {event.get('home_team', '')} vs {event.get('away_team', '')}\n"
                                f"📊 Mercato: <b>{m_label}</b>\n"
                                f"🎯 Esito: <b>{name}{pt_str}</b>\n"
                                f"📉 Quota ({bm.get('title', '')}): <b>{op:.2f} ➔ {curr:.2f}</b>\n"
                                f"⏱ Inizio tra <b>{int(mins)} min</b> (ore {ora})"
                            )


if __name__ == "__main__":
    threading.Thread(target=run_web_server, daemon=True).start()
    threading.Thread(target=telegram_listener, args=(pending_bets,), daemon=True).start()

    send_telegram(
        "✅ <b>Bot Dropping Odds avviato (con verifica esiti automatica)!</b>\n\n"
        "Usa i pulsanti qui sotto (o invia <code>/sport</code>) per attivare o disattivare gli sport:",
        reply_markup=build_sport_keyboard(),
    )

    while True:
        try:
            check_odds()
            check_results(pending_bets)
        except Exception as e:
            print("Errore imprevisto:", e, flush=True)
        time.sleep(CHECK_INTERVAL_SECONDS)
