import streamlit as st
import pandas as pd
import numpy as np
import json
import os
import time
import requests
from pathlib import Path
from io import BytesIO
from datetime import datetime, date, time as dt_time, timedelta
from zoneinfo import ZoneInfo
from dotenv import load_dotenv

# =========================================================
# FINWIN PRO ULTIMATE - ANALYSIS ONLY (NO AUTO ORDERS)
# =========================================================
st.set_page_config(
    page_title="FINWIN PRO ULTIMATE",
    page_icon="📊",
    layout="wide"
)

BASE = Path(__file__).parent
load_dotenv(BASE / ".env")

DHAN_ACCESS_TOKEN = os.getenv("DHAN_ACCESS_TOKEN", "").strip()
DHAN_CLIENT_ID = os.getenv("DHAN_CLIENT_ID", "").strip()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
DHAN_INTRADAY_URL = "https://api.dhan.co/v2/charts/intraday"
WEBHOOK_FILE = BASE / "FINWIN_WEBHOOK_SIGNALS.json"
IST = ZoneInfo("Asia/Kolkata")

# IDs match the existing option_chain.py configuration supplied by the user.
# Dhan candle API uses IDX_I + INDEX for indices. Each symbol is validated at runtime.
MARKETS = {
    "NIFTY": {
        "csv": "FINWIN_NIFTY_OPTION_CHAIN.csv",
        "security_id": "13",
        "segment": "IDX_I",
        "instrument": "INDEX"
    },
    "BANKNIFTY": {
        "csv": "FINWIN_BANKNIFTY_OPTION_CHAIN.csv",
        "security_id": "25",
        "segment": "IDX_I",
        "instrument": "INDEX"
    },
    "SENSEX": {
        "csv": "FINWIN_SENSEX_OPTION_CHAIN.csv",
        "security_id": "51",
        "segment": "IDX_I",
        "instrument": "INDEX"
    }
}

st.markdown("""
<style>
.main {background:#101820;}
h1 {color:#00D7A0;}
h2,h3 {color:white;}
[data-testid="stMetricValue"] {color:#00D7A0;}
</style>
""", unsafe_allow_html=True)

st.title("FINWIN PRO ULTIMATE")
st.caption("MULTI INDEX | OPTION CHAIN | DHAN 5-MIN TECHNICAL ENGINE | ANALYSIS ONLY")

# Permanent one-second rerun for countdown. Data fetches are cached for 55 seconds.
try:
    from streamlit_autorefresh import st_autorefresh
    st_autorefresh(interval=1000, key="finwin_permanent_timer")
    remaining = 60 - (int(time.time()) % 60)
    st.info(f"🟢 AUTO REFRESH PERMANENT ON  |  NEXT REFRESH: {remaining:02d} SECONDS")
except ImportError:
    st.error("Auto refresh package missing. Run: pip install streamlit-autorefresh")

if st.button("🔄 REFRESH NOW"):
    st.cache_data.clear()
    st.rerun()

st.caption("Dashboard redraws every second. Dhan candles are cached for 55 seconds; option-chain CSV refresh remains controlled by option_chain.py.")

# ALERT SETTINGS: Telegram credentials are read only from the local .env file.
with st.sidebar.expander("🔔 FINWIN PRO ALERT SETTINGS", expanded=True):
    dashboard_alerts_on = st.checkbox("Dashboard popup alerts", value=True, key="dashboard_alerts_on")
    sound_alerts_on = st.checkbox("Sound alert", value=True, key="sound_alerts_on")
    telegram_alerts_on = st.checkbox("Telegram alerts", value=True, key="telegram_alerts_on")
    if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID:
        st.caption("Telegram: credentials detected locally")
    else:
        st.caption("Telegram: setup pending (.env keys required)")


def send_telegram_alert(message):
    """Send a Telegram message without displaying or logging credentials."""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return False, "Telegram bot token/chat ID missing in local .env"
    try:
        response = requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
            json={"chat_id": TELEGRAM_CHAT_ID, "text": message},
            timeout=10
        )
        if response.status_code == 200 and response.json().get("ok"):
            return True, "sent"
        return False, f"Telegram API returned HTTP {response.status_code}"
    except requests.RequestException:
        return False, "Telegram connection failed; check internet and bot settings"
    except Exception:
        return False, "Telegram alert failed"


def play_alert_sound():
    # Browser autoplay may require the user to allow sound for localhost.
    try:
        import streamlit.components.v1 as components
        components.html("""<script>
        try {
          const Ctx = window.AudioContext || window.webkitAudioContext;
          if (Ctx) {
            const ctx = new Ctx();
            const osc = ctx.createOscillator();
            const gain = ctx.createGain();
            osc.type = 'sine'; osc.frequency.value = 880;
            gain.gain.value = 0.12;
            osc.connect(gain); gain.connect(ctx.destination);
            osc.start(); osc.stop(ctx.currentTime + 0.22);
          }
        } catch (e) {}
        </script>""", height=0, width=0)
    except Exception:
        pass


def process_signal_alert(market_name, signal):
    """Alert only on a new BUY CALL/BUY PUT WATCH transition, never on initial load."""
    state_key = f"finwin_last_alert_signal_{market_name}"
    previous = st.session_state.get(state_key)
    st.session_state[state_key] = signal
    if previous is None or signal == previous:
        return
    if signal not in ("BUY CALL WATCH", "BUY PUT WATCH"):
        return

    message = (
        f"FINWIN PRO ULTIMATE ALERT\nMarket: {market_name}\nSignal: {signal}\n"
        f"Time: {datetime.now(IST).strftime('%d-%m-%Y %H:%M:%S IST')}\n"
        "Analysis/watch signal only. Verify live prices; no automatic orders."
    )
    if dashboard_alerts_on:
        st.toast(f"{market_name}: {signal}", icon="🔔")
        st.success(f"🔔 NEW ALERT: {market_name} — {signal}")
    if sound_alerts_on:
        play_alert_sound()
    if telegram_alerts_on:
        ok, detail = send_telegram_alert(message)
        if not ok:
            st.warning(f"{market_name}: Telegram alert not sent ({detail}).")


def num(series):
    return pd.to_numeric(series, errors="coerce").fillna(0)

def load_market(name, config):
    path = BASE / config["csv"]
    if not path.exists():
        return None, {}, None
    try:
        df = pd.read_csv(path)
    except Exception as e:
        st.error(f"{name} CSV error: {e}")
        return None, {}, None

    meta = {}
    meta_path = BASE / f"FINWIN_{name}_META.json"
    if meta_path.exists():
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
        except Exception:
            pass
    return df, meta, path

def load_webhook(name):
    if not WEBHOOK_FILE.exists():
        return {}
    try:
        with open(WEBHOOK_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get(name, {})
    except Exception:
        return {}

def safe_float(value):
    try:
        result = float(value)
        return result if np.isfinite(result) else 0.0
    except (TypeError, ValueError):
        return 0.0

@st.cache_data(ttl=55, show_spinner=False)
def fetch_dhan_5m(security_id, segment, instrument, access_token, fetch_minute):
    """Fetch recent Dhan 5-minute candles. Never returns or displays the token."""
    if not access_token:
        return None, "DHAN_ACCESS_TOKEN missing in .env"

    now = datetime.now(IST)
    # Look back 7 calendar days so weekends/holidays still include the last session.
    start = now - timedelta(days=7)
    # Dhan intraday endpoint expects date-time strings.
    payload = {
        "securityId": str(security_id),
        "exchangeSegment": segment,
        "instrument": instrument,
        "interval": "5",
        "oi": False,
        "fromDate": start.strftime("%Y-%m-%d %H:%M:%S"),
        "toDate": now.strftime("%Y-%m-%d %H:%M:%S")
    }
    headers = {
        "access-token": access_token,
        "Accept": "application/json",
        "Content-Type": "application/json"
    }

    try:
        response = requests.post(
            DHAN_INTRADAY_URL,
            headers=headers,
            json=payload,
            timeout=15
        )
        if response.status_code != 200:
            return None, f"Dhan API HTTP {response.status_code}: {response.text[:250]}"
        raw = response.json()
        if not isinstance(raw, dict):
            return None, "Unexpected Dhan API response."
        # Accept the documented root response and a wrapped data object if returned.
        if isinstance(raw.get("data"), dict) and "timestamp" in raw["data"]:
            raw = raw["data"]
        required = ["timestamp", "open", "high", "low", "close"]
        if not all(k in raw for k in required):
            msg = raw.get("errorMessage") or raw.get("remarks") or "Candle fields missing in API response."
            return None, str(msg)[:250]

        lengths = [len(raw.get(k, [])) for k in required]
        if not lengths or min(lengths) == 0:
            return None, "No 5-minute candles returned."

        count = min(lengths + [len(raw.get("volume", [])) if "volume" in raw else min(lengths)])
        frame = pd.DataFrame({
            "timestamp": raw["timestamp"][:count],
            "open": raw["open"][:count],
            "high": raw["high"][:count],
            "low": raw["low"][:count],
            "close": raw["close"][:count],
            "volume": raw.get("volume", [0] * count)[:count]
        })
        frame["timestamp"] = pd.to_numeric(frame["timestamp"], errors="coerce")
        for col in ["open", "high", "low", "close", "volume"]:
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
        frame = frame.dropna(subset=["timestamp", "open", "high", "low", "close"])
        if frame.empty:
            return None, "Candle response contained no valid rows."

        # Dhan normally returns Unix seconds; tolerate milliseconds defensively.
        timestamp_unit = "ms" if frame["timestamp"].abs().max() > 1e12 else "s"
        if timestamp_unit == "ms":
            frame["timestamp"] = frame["timestamp"] / 1000.0
        frame["datetime"] = pd.to_datetime(frame["timestamp"], unit="s", utc=True).dt.tz_convert("Asia/Kolkata")
        # Exclude the currently forming 5-minute candle.
        now_epoch = now.timestamp()
        frame = frame[(frame["timestamp"] + 5 * 60) <= now_epoch].copy()
        frame = frame.sort_values("timestamp").drop_duplicates("timestamp").reset_index(drop=True)

        if len(frame) < 30:
            return None, f"Only {len(frame)} completed candles. At least 30 are required."
        return frame, None
    except requests.RequestException as e:
        return None, f"Dhan connection error: {e}"
    except Exception as e:
        return None, f"Dhan data error: {e}"

def calculate_indicators(candles):
    d = candles.copy()
    close = d["close"]
    high = d["high"]
    low = d["low"]

    d["ema9"] = close.ewm(span=9, adjust=False).mean()
    d["ema21"] = close.ewm(span=21, adjust=False).mean()

    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    avg_loss = loss.ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    d["rsi"] = 100 - (100 / (1 + rs))
    d.loc[(avg_loss == 0) & (avg_gain > 0), "rsi"] = 100
    d.loc[(avg_gain == 0) & (avg_loss > 0), "rsi"] = 0

    prev_close = close.shift(1)
    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs()
    ], axis=1).max(axis=1)

    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = pd.Series(np.where((up_move > down_move) & (up_move > 0), up_move, 0), index=d.index)
    minus_dm = pd.Series(np.where((down_move > up_move) & (down_move > 0), down_move, 0), index=d.index)
    atr = tr.ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    plus_di = 100 * plus_dm.ewm(alpha=1/14, adjust=False, min_periods=14).mean() / atr.replace(0, np.nan)
    minus_di = 100 * minus_dm.ewm(alpha=1/14, adjust=False, min_periods=14).mean() / atr.replace(0, np.nan)
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    d["adx"] = dx.ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    d["plus_di"] = plus_di
    d["minus_di"] = minus_di

    # Index candle volume may be zero. In that case VWAP is explicitly unavailable.
    typical = (high + low + close) / 3
    vol = d["volume"].clip(lower=0)
    if vol.sum() > 0:
        d["vwap"] = (typical * vol).cumsum() / vol.cumsum().replace(0, np.nan)
    else:
        d["vwap"] = np.nan

    return d

def technical_signal(config):
    candles, error = fetch_dhan_5m(
        config["security_id"], config["segment"], config["instrument"],
        DHAN_ACCESS_TOKEN, int(time.time() // 55)
    )
    if error:
        return {"ok": False, "error": error}

    ind = calculate_indicators(candles)
    last = ind.iloc[-1]
    prev = ind.iloc[-2]

    values = {
        "close": safe_float(last["close"]),
        "ema9": safe_float(last["ema9"]),
        "ema21": safe_float(last["ema21"]),
        "rsi": safe_float(last["rsi"]),
        "adx": safe_float(last["adx"]),
        "plus_di": safe_float(last["plus_di"]),
        "minus_di": safe_float(last["minus_di"]),
        "vwap": safe_float(last["vwap"]) if pd.notna(last["vwap"]) else None,
        "candle_time": last["datetime"].strftime("%d-%m-%Y %H:%M")
    }

    ready = all(pd.notna(last[k]) for k in ["ema9", "ema21", "rsi", "adx", "plus_di", "minus_di"])
    if not ready:
        return {"ok": False, "error": "Indicator history is not ready yet."}

    # Core direction: EMA 9/21 + RSI + ADX directional confirmation.
    bull = (
        last["ema9"] > last["ema21"]
        and last["rsi"] >= 55
        and last["adx"] >= 20
        and last["plus_di"] > last["minus_di"]
    )
    bear = (
        last["ema9"] < last["ema21"]
        and last["rsi"] <= 45
        and last["adx"] >= 20
        and last["minus_di"] > last["plus_di"]
    )

    if bull:
        direction = "BUY CALL"
    elif bear:
        direction = "BUY PUT"
    else:
        direction = "WAIT"

    vwap_status = "N/A (index volume is zero)" if values["vwap"] is None else (
        "ABOVE VWAP" if values["close"] > values["vwap"] else "BELOW VWAP"
    )

    # If VWAP exists, it must agree. If Dhan reports zero index volume, VWAP is not used.
    if values["vwap"] is not None:
        if direction == "BUY CALL" and values["close"] <= values["vwap"]:
            direction = "WAIT"
        elif direction == "BUY PUT" and values["close"] >= values["vwap"]:
            direction = "WAIT"

    values.update({
        "ok": True,
        "signal": direction,
        "vwap_status": vwap_status,
        "candles": len(ind),
        "adx_strength": "STRONG" if values["adx"] >= 25 else "MODERATE"
    })
    return values

def market_dashboard(name, config):
    st.header(name)
    df, meta, csv_path = load_market(name, config)

    if df is None:
        st.error(f"Missing or unreadable file: {config['csv']}")
        return None

    required = ["Strike", "CE_OI", "PE_OI"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        st.error("Missing columns: " + ", ".join(missing))
        st.write("Available columns:", list(df.columns))
        return None

    for col in ["Strike", "CE_OI", "PE_OI"]:
        df[col] = num(df[col])

    ce_total = df["CE_OI"].sum()
    pe_total = df["PE_OI"].sum()
    pcr = pe_total / ce_total if ce_total > 0 else 0

    spot = safe_float(meta.get("spot", meta.get("Spot", 0)))
    if df.empty:
        st.warning("Option Chain is empty.")
        return df

    atm = 0
    atm_row = None
    if spot > 0:
        atm_row = (df["Strike"] - spot).abs().idxmin()
        atm = float(df.loc[atm_row, "Strike"])

    ce_max = float(df.loc[df["CE_OI"].idxmax(), "Strike"]) if ce_total > 0 else 0
    pe_max = float(df.loc[df["PE_OI"].idxmax(), "Strike"]) if pe_total > 0 else 0

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("SPOT PRICE", f"{spot:,.2f}" if spot else "N/A")
    c2.metric("ATM STRIKE", f"{atm:,.0f}" if atm else "N/A")
    c3.metric("PCR", f"{pcr:.2f}" if ce_total else "N/A")
    c4.metric("TOTAL STRIKES", len(df))

    c5, c6 = st.columns(2)
    c5.metric("HIGHEST CE OI STRIKE", f"{ce_max:,.0f}")
    c6.metric("HIGHEST PE OI STRIKE", f"{pe_max:,.0f}")

    if ce_total <= 0 or pe_total <= 0:
        bias, reason = "WAIT", "OI data unavailable."
    elif pcr >= 1.20:
        bias, reason = "BULLISH BIAS", "PCR elevated; price confirmation is required."
    elif pcr <= 0.80:
        bias, reason = "BEARISH BIAS", "PCR low; price confirmation is required."
    else:
        bias, reason = "NEUTRAL", "PCR is in the neutral zone."

    st.subheader("FINWIN PRO SIGNAL ENGINE")
    if bias == "BULLISH BIAS":
        st.success("OPTION CHAIN: " + bias)
    elif bias == "BEARISH BIAS":
        st.error("OPTION CHAIN: " + bias)
    else:
        st.warning("OPTION CHAIN: " + bias)
    st.write("Analysis:", reason)

    # Dhan 5-minute technical engine
    st.subheader("DHAN 5-MINUTE TECHNICAL CONFIRMATION")
    tech = technical_signal(config)

    if tech.get("ok"):
        t1, t2, t3, t4 = st.columns(4)
        t1.metric("5M CLOSE", f"{tech['close']:,.2f}")
        t2.metric("EMA 9 / 21", f"{tech['ema9']:,.2f} / {tech['ema21']:,.2f}")
        t3.metric("RSI 14", f"{tech['rsi']:.1f}")
        t4.metric("ADX 14", f"{tech['adx']:.1f} ({tech['adx_strength']})")

        v1, v2, v3 = st.columns(3)
        v1.metric("VWAP", f"{tech['vwap']:,.2f}" if tech["vwap"] is not None else "N/A")
        v2.metric("DIRECTIONAL DI", f"+DI {tech['plus_di']:.1f} / -DI {tech['minus_di']:.1f}")
        v3.metric("COMPLETED CANDLES", tech["candles"])
        st.caption(f"VWAP status: {tech['vwap_status']} | Last completed candle: {tech['candle_time']}")

        if tech["signal"] == "BUY CALL":
            st.success("TECHNICAL SIGNAL: BUY CALL")
        elif tech["signal"] == "BUY PUT":
            st.error("TECHNICAL SIGNAL: BUY PUT")
        else:
            st.warning("TECHNICAL SIGNAL: WAIT")
    else:
        st.error("TECHNICAL DATA UNAVAILABLE: " + tech.get("error", "Unknown error"))

    # Retain legacy webhook as informational only; Dhan is now the technical source.
    hook = load_webhook(name)
    hook_signal = str(hook.get("signal", "")).upper()
    hook_time = hook.get("time", "")
    if hook_signal in ["BUY CALL", "BUY PUT", "EXIT", "WAIT"]:
        st.caption(f"Legacy TradingView webhook (information only): {hook_signal} | {hook_time}")

    # Strict combined signal: option-chain bias and Dhan technical direction must align.
    tech_signal = tech.get("signal", "WAIT") if tech.get("ok") else "WAIT"
    if bias == "BULLISH BIAS" and tech_signal == "BUY CALL":
        final_signal = "BUY CALL WATCH"
    elif bias == "BEARISH BIAS" and tech_signal == "BUY PUT":
        final_signal = "BUY PUT WATCH"
    else:
        final_signal = "WAIT - CONFIRMATION PENDING"

    # Transition-based alerts: no repeated message every one-second rerun.
    process_signal_alert(name, final_signal)

    st.subheader("FINAL TRADING SIGNAL")
    if final_signal == "BUY CALL WATCH":
        st.success(final_signal)
    elif final_signal == "BUY PUT WATCH":
        st.error(final_signal)
    else:
        st.warning(final_signal)

    # Combined planner box: only populate levels when both engines agree and LTP is valid.
    planner_ce = planner_pe = None
    if atm_row is not None:
        planner_row = df.loc[atm_row]
        if "CE_LTP" in df.columns:
            value = pd.to_numeric(planner_row["CE_LTP"], errors="coerce")
            planner_ce = float(value) if pd.notna(value) and value > 0 else None
        if "PE_LTP" in df.columns:
            value = pd.to_numeric(planner_row["PE_LTP"], errors="coerce")
            planner_pe = float(value) if pd.notna(value) and value > 0 else None

    planner_side = "CE" if final_signal == "BUY CALL WATCH" else ("PE" if final_signal == "BUY PUT WATCH" else "")
    planner_entry = planner_ce if planner_side == "CE" else (planner_pe if planner_side == "PE" else None)
    st.subheader("FINWIN PRO TRADE PLANNER BOX")
    with st.container(border=True):
        st.caption("ATM option reference levels | Analysis only | No automatic orders")
        if planner_entry is not None and planner_entry > 0:
            planner_sl = round(planner_entry * 0.80, 2)
            planner_risk = planner_entry - planner_sl
            planner_targets = [round(planner_entry + planner_risk * n, 2) for n in (1, 2, 3)]
            p1, p2, p3, p4 = st.columns(4)
            p1.metric("ATM STRIKE", f"{atm:,.0f}" if atm else "N/A")
            p2.metric("OPTION TYPE", planner_side)
            p3.metric("ENTRY LTP", f"{planner_entry:.2f}")
            p4.metric("STOP LOSS", f"{planner_sl:.2f}")
            q1, q2, q3 = st.columns(3)
            q1.metric("TARGET 1", f"{planner_targets[0]:.2f}")
            q2.metric("TARGET 2", f"{planner_targets[1]:.2f}")
            q3.metric("TARGET 3", f"{planner_targets[2]:.2f}")
            st.success(final_signal)
            st.caption("Illustrative only: 20% premium stop distance and 1R/2R/3R targets. Not backtested or validated; verify live LTP, spread and CSV freshness.")
        else:
            p1, p2, p3 = st.columns(3)
            p1.metric("ATM STRIKE", f"{atm:,.0f}" if atm else "N/A")
            p2.metric("OPTION TYPE", "WAIT")
            p3.metric("ENTRY / SL / TARGETS", "N/A")
            st.warning("WAIT - aligned confirmation and a valid ATM option LTP are required.")

    # ATM strike and option premium
    st.subheader("STRIKE PRICE & ENTRY ANALYSIS")
    ce_ltp = None
    pe_ltp = None
    if atm_row is not None:
        row = df.loc[atm_row]
        if "CE_LTP" in df.columns:
            val = pd.to_numeric(row["CE_LTP"], errors="coerce")
            ce_ltp = float(val) if pd.notna(val) and val > 0 else None
        if "PE_LTP" in df.columns:
            val = pd.to_numeric(row["PE_LTP"], errors="coerce")
            pe_ltp = float(val) if pd.notna(val) and val > 0 else None

    s1, s2 = st.columns(2)
    s1.metric("ATM CE STRIKE", f"{atm:,.0f}" if atm else "N/A")
    s2.metric("ATM PE STRIKE", f"{atm:,.0f}" if atm else "N/A")
    l1, l2 = st.columns(2)
    l1.metric("CE LTP", f"{ce_ltp:.2f}" if ce_ltp is not None else "N/A")
    l2.metric("PE LTP", f"{pe_ltp:.2f}" if pe_ltp is not None else "N/A")

    st.caption("ATM option prices come from the option-chain CSV. Verify that the CSV is fresh before using these reference prices.")

    st.subheader("ENTRY / STOP LOSS / TARGET PLANNER")
    selected_ltp = None
    selected_side = ""
    if final_signal == "BUY CALL WATCH":
        selected_ltp, selected_side = ce_ltp, "CE"
    elif final_signal == "BUY PUT WATCH":
        selected_ltp, selected_side = pe_ltp, "PE"

    if selected_ltp is not None and selected_ltp > 0:
        entry = float(selected_ltp)
        sl = round(entry * 0.80, 2)
        risk = entry - sl
        targets = [round(entry + risk * n, 2) for n in (1, 2, 3)]
        a, b, c = st.columns(3)
        a.metric("ENTRY LTP", f"{entry:.2f}")
        b.metric("ILLUSTRATIVE SL", f"{sl:.2f}")
        c.metric("OPTION", selected_side)
        d, e, f = st.columns(3)
        d.metric("TARGET 1", f"{targets[0]:.2f}")
        e.metric("TARGET 2", f"{targets[1]:.2f}")
        f.metric("TARGET 3", f"{targets[2]:.2f}")
        st.caption("Illustrative premium levels only: 20% stop distance and 1R/2R/3R targets. Not backtested or validated.")
    else:
        st.info("Entry, SL and Targets are pending aligned Option Chain + Dhan confirmation and valid option LTP.")

    st.subheader("CALL / PUT OPTION CHAIN")
    if atm:
        view = df.copy()
        view["Distance"] = (view["Strike"] - atm).abs()
        view = view.sort_values("Distance").head(21)
        view = view.sort_values("Strike").drop(columns=["Distance"])
    else:
        view = df
    st.dataframe(view, width="stretch", hide_index=True)

    modified = pd.Timestamp(os.path.getmtime(csv_path), unit="s")
    st.caption("Option-chain CSV last modified: " + modified.strftime("%d-%m-%Y %H:%M:%S"))
    return df

# INDEX TABS
tabs = st.tabs(["NIFTY", "BANKNIFTY", "SENSEX", "EXCEL DOWNLOAD"])
all_data = {}

for tab, (name, config) in zip(tabs[:3], MARKETS.items()):
    with tab:
        all_data[name] = market_dashboard(name, config)

# EXCEL EXPORT
with tabs[3]:
    st.header("FINWIN PRO EXCEL EXPORT")
    available = {name: df for name, df in all_data.items() if df is not None}
    if available:
        output = BytesIO()
        with pd.ExcelWriter(output, engine="openpyxl") as writer:
            for name, df in available.items():
                df.to_excel(writer, sheet_name=name, index=False)
        st.download_button(
            "DOWNLOAD FINWIN PRO EXCEL",
            data=output.getvalue(),
            file_name="FINWIN_PRO_ULTIMATE.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
    else:
        st.warning("No market data available.")

st.divider()
st.caption("FINWIN PRO ULTIMATE | ANALYSIS ONLY | NO AUTOMATIC ORDERS")
st.caption("Signals are rule-based watch signals, not guaranteed trade recommendations. Check live price, liquidity, spread and completed candle status.")
