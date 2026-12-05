import os
import time
import threading
import requests
from http.server import HTTPServer, BaseHTTPRequestHandler
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

TELEGRAM_TOKEN = "9151987544:AAELBtXt-TybnuUuNOpJ2Ntbd9wLovvZU1M"
TELEGRAM_CHAT_ID = "508664279"
ODDS_API_KEY = "b66e1ede172dbe46b422d5df5a1b565e"

SPORTS = (
    "icehockey_nhl",
    "basketball_nba",
    "basketball_euroleague"
)

MIN_DROP_PERCENT = 12.0
MIN_ODDS = 1.50
MAX_ODDS = 2.60
ALERT_WINDOW_MIN = 60
ALERT_WINDOW_MAX = 15

CHECK_INTERVAL_SECONDS = 1500

opening_odds = {}
alerted_matches = set()
sport_events = {s: {} for s in SPORTS}
last_full_scan = {s: 0.0 for s in SPORTS}
pending_bets = {}


def build_url(codes, path):
    base = "".join(chr(c) for c in codes)
    return base + path


TG_BASE = (104, 116, 116, 112, 115, 58, 47, 47, 97, 112, 105, 46, 116, 101, 108, 101, 103, 114, 97, 109, 46, 111, 114, 103)
ODDS_BASE = (104, 116, 116, 112, 115, 58, 47, 47, 97, 112, 105, 46, 116, 104, 101, 45, 111, 100, 100, 115, 45, 97, 112, 105, 46, 99, 111, 109)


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
    url = build_url(TG_BASE, f"/bot{TELEGRAM_TOKEN}/sendMessage")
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


def evaluate_bet(bet, home_score, away_score):
    m_key = bet["market"]
    outcome = bet["outcome"]
    point = float(bet["point"]) if bet["point"] != "" else 0.0

    if m_key == "totals":
        total = home_score + away_score
        if outcome == "Over":
            if total > point:
                return "VINTO", "✅"
            elif total < point:
                return "PERSO", "❌"
            return "RIMBORSATO (PUSH)", "➖"
        elif outcome == "Under":
            if total < point:
                return "VINTO", "✅"
            elif total > point:
                return "PERSO", "❌"
            return "RIMBORSATO (PUSH)", "➖"

    elif m_key == "spreads":
        if outcome == bet["home_team"]:
            diff = (home_score + point) - away_score
        else:
            diff = (away_score + point) - home_score

        if diff > 0:
            return "VINTO", "✅"
        elif diff < 0:
            return "PERSO", "❌"
        return "RIMBORSATO (PUSH)", "➖"

    return None, None
def check_results(now_ts):
    sports_to_check = set()
    for bet in pending_bets.values():
        if now_ts >= (bet["start_ts"] + 12600):
            sports_to_check.add(bet["sport"])

    for sport in sports_to_check:
        url = build_url(ODDS_BASE, f"/v4/sports/{sport}/scores/")
        params = {
            "apiKey": ODDS_API_KEY,
            "daysFrom": 1
        }
        try:
            res = requests.get(url, params=params, timeout=15)
        except Exception as e:
            print("Errore connessione scores:", sport, e, flush=True)
            continue

        if res.status_code != 200:
            print("Errore API scores:", sport, res.status_code, flush=True)
            continue

        scores_by_id = {}
        for ev in res.json():
            if ev.get("completed") and ev.get("scores"):
                scores_by_id[ev["id"]] = ev["scores"]

        for bet_key in tuple(pending_bets.keys()):
            bet = pending_bets[bet_key]
            if bet["sport"] != sport:
                continue

            if now_ts > (bet["start_ts"] + 86400):
                pending_bets.pop(bet_key, None)
                continue

            ev_scores = scores_by_id.get(bet["match_id"])
            if not ev_scores:
                continue

            home_score = None
            away_score = None
            for s in ev_scores:
                if s.get("name") == bet["home_team"]:
                    home_score = float(s.get("score", 0))
                elif s.get("name") == bet["away_team"]:
                    away_score = float(s.get("score", 0))

            if home_score is None or away_score is None:
                continue

            status_txt, icon = evaluate_bet(bet, home_score, away_score)
            if status_txt:
                point_str = f" ({bet['point']})" if bet["point"] != "" else ""
                msg = (
                    f"{icon} <b>ESITO PRONOSTICO: {status_txt}</b>\n\n"
                    f"🏆 <b>{bet['sport_title']}</b>\n"
                    f"⚔️ {bet['home_team']} vs {bet['away_team']}\n"
                    f"🔢 Risultato finale: <b>{int(home_score)} - {int(away_score)}</b>\n"
                    f"📊 Mercato: <b>{bet['m_label']}</b>\n"
                    f"🎯 Giocata: <b>{bet['outcome']}{point_str}</b> @ <b>{bet['price']:.2f}</b>"
                )
                send_telegram(msg)
                pending_bets.pop(bet_key, None)


def check_odds():
    now = datetime.now(timezone.utc)
    now_ts = now.timestamp()

    if pending_bets:
        check_results(now_ts)

    for sport in SPORTS:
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

        url = build_url(ODDS_BASE, f"/v4/sports/{sport}/odds/")
        params = {
            "apiKey": ODDS_API_KEY,
            "regions": "eu",
            "markets": "spreads,totals",
            "oddsFormat": "decimal"
        }

        try:
            res = requests.get(url, params=params, timeout=15)
        except Exception as e:
            print("Errore connessione:", sport, e, flush=True)
            continue

        if res.status_code != 200:
            print("Errore API:", sport, res.status_code, res.text, flush=True)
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
            start_ts = start_dt.timestamp()
            sport_events[sport][match_id] = start_ts
            minutes_to_start = (start_dt - now).total_seconds() / 60.0

            if minutes_to_start < 0:
                continue

            bookmakers = event.get("bookmakers")
            if not bookmakers or not isinstance(bookmakers, list):
                continue

            target_bm = next(iter(bookmakers))
            for b in bookmakers:
                if b.get("key") == "pinnacle":
                    target_bm = b
                    break

            for market in target_bm.get("markets", ()):
                m_key = market.get("key", "")
                m_label = "Asian Handicap / Spread" if m_key == "spreads" else "Over/Under"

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

                            pending_bets[key] = {
                                "sport": sport,
                                "sport_title": event.get("sport_title", ""),
                                "match_id": match_id,
                                "home_team": event.get("home_team", ""),
                                "away_team": event.get("away_team", ""),
                                "market": m_key,
                                "m_label": m_label,
                                "outcome": outcome_name,
                                "point": point,
                                "price": current_price,
                                "start_ts": start_ts
                            }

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
    print("Avvio bot Dropping Odds + Verifica Esiti...", flush=True)
    send_telegram("✅ <b>Bot Dropping Odds avviato (con verifica esiti automatica)!</b>")

    while True:
        try:
            check_odds()
        except Exception as e:
            print("Errore imprevisto:", e, flush=True)
        time.sleep(CHECK_INTERVAL_SECONDS)
