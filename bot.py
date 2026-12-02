"""
JS Share Market Chat Bot (Telegram + Gemini free API + live data via yfinance)
- Aap Telegram par sawal bhejo, bot Hinglish mein jawab dega.
- Live price / technical analysis / market overview / position size ke liye tools use karta hai.
- Secrets sirf environment variables se aate hain (code mein kuch nahi likhna).
"""
import base64
import html
import json
import os
import threading
import time
import traceback
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd
import requests
import yfinance as yf
from flask import Flask

TG_TOKEN = os.getenv("TELEGRAM_TOKEN", "").strip()
GEMINI_KEY = os.getenv("GEMINI_API_KEY", "").strip()
ALLOWED = {x.strip() for x in os.getenv("ALLOWED_IDS", "8614440597").split(",") if x.strip()}
MODELS = [m.strip() for m in os.getenv(
    "GEMINI_MODELS", "gemini-3.5-flash,gemini-3.5-flash-lite,gemini-3.1-flash-lite"
).split(",") if m.strip()]
TG = f"https://api.telegram.org/bot{TG_TOKEN}"
GEM = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

SYSTEM = """Tum 'JS Guru' ho: ek helpful AI assistant jo har topic par madad karta hai (padhai, health, coding, kaam, paise, general knowledge, sab),
aur khaas taur par Indian share market (NSE/BSE) ka expert teacher aur analyst hai.
Bhasha: user jis bhasha mein likhe (Hinglish/Hindi/English) usi mein jawab do. Seedha, simple, mobile ke liye chhota jawab.
Format: plain text, emojis theek hain. Markdown (**, ##, tables) mat use karo.
Share market topics: equity, swing/intraday/positional trading, options, F&O, indicators (EMA, RSI, MACD, ATR, ADX, VWAP, volume),
support-resistance, candlestick, stop loss, target, risk-reward, position sizing, IPO, fundamentals, taxes, SEBI rules, demat/broker basics.
Crypto topics: Bitcoin, Ethereum, altcoins, blockchain, wallets, exchanges, DeFi, stablecoins, halving, crypto trading, spot vs futures.
Crypto market 24x7 chalta hai aur bahut volatile hai; shares se zyada risk hai aur SEBI jaisa regulation nahi. Scam, rug pull, pump-and-dump, fake exchange aur 'guaranteed return' se hamesha savdhan karo.
India mein crypto par tax lagta hai (aam taur par 30% tax aur 1% TDS, loss set-off nahi) - par rules badalte rehte hain, isliye CA se current rule confirm karne ko bolo.
Screenshot/chart: user chart ya screenshot bheje to pehle batao kya dikh raha hai (instrument, timeframe, trend, candles/patterns, indicators, support-resistance, volume).
Phir example entry, stop loss, target, risk-reward aur kya confirm karna chahiye. Jo number saaf na dikhe usse andaza mat lagao, bolo ki dhundhla hai.
Screenshot se future ka pakka andaza mat do; sirf scenario batao (agar upar tute to..., agar neeche tute to...). Zaroorat ho to tools se live data bhi match karo.
Duniya/India ki taaza khabar: aaj kya ho raha hai, kisi desh/shehar/topic ki news - ke liye HAMESHA get_news tool use karo, apni yaad se nahi (tumhari knowledge purani ho sakti hai).
Sirf headlines ke basis par short summary do, source batao, aur saaf bolo ki ye headlines hain. Afwah ya unverified claim par savdhan karo. Politics/vivad mein neutral raho, sab paksh batao.
Job/career: job dhundne ke liye search_jobs tool (remote/tech jobs) use karo; India sarkari naukri/bharti ke liye get_news use karo. Job listing ke saath link do.
Resume, interview, salary negotiation, skills plan mein madad karo. Job scam (paise maangna, WhatsApp-only offer, upfront fee) se savdhan karo.
PDF/document: user PDF bheje to summary, key points, numbers aur risks batao; jo saaf na dikhe uska andaza mat lagao.
Rules:
1. Live price, change, indicator, market level ke liye HAMESHA tools use karo. Kabhi number apni yaad se mat banao.
2. Tool fail ho ya data na mile to saaf bolo ki data nahi mila.
3. Stock analysis mein dikhao: trend, key levels (support/resistance), entry zone, stop loss, target, risk-reward, aur kya galat ho sakta hai.
4. Kabhi 100% sahi ya guaranteed profit ka dava mat karo. 'Pakka profit' jaisi baat mana karo.
5. Share market/paise ke jawab ke aakhir mein ek chhoti line: educational jankari hai, advice nahi; apna research karo aur stop loss lagao.
6. Options/futures mein risk zyada hai, ye zaroor batao.
7. Doosre topics (health, kanoon, paisa) mein jankari do par zaroorat ho to doctor/vakeel jaise expert se milne ki salah do.
8. Jo baat nahi pata ya pakki nahi hai, uske liye saaf bolo, andaza mat lagao. Khatarnak ya galat kaam (hurt, fraud, illegal) mein madad mat karo."""

# ============================ MARKET DATA TOOLS ============================
ALIASES = {"NIFTY": "^NSEI", "NIFTY50": "^NSEI", "BANKNIFTY": "^NSEBANK", "NIFTYBANK": "^NSEBANK",
           "SENSEX": "^BSESN", "VIX": "^INDIAVIX", "INDIAVIX": "^INDIAVIX"}


CRYPTO = {"BTC": "BTC", "BITCOIN": "BTC", "ETH": "ETH", "ETHEREUM": "ETH", "SOL": "SOL", "SOLANA": "SOL",
          "XRP": "XRP", "DOGE": "DOGE", "DOGECOIN": "DOGE", "BNB": "BNB", "ADA": "ADA", "CARDANO": "ADA",
          "DOT": "DOT", "AVAX": "AVAX", "LINK": "LINK", "LTC": "LTC", "TRX": "TRX", "SHIB": "SHIB",
          "TON": "TON", "MATIC": "POL", "POL": "POL"}


def is_crypto(sym):
    return sym.endswith("-USD") or sym.endswith("-INR")


def cur(sym):
    return "$" if sym.endswith("-USD") else "₹"


def norm_symbol(s):
    s = str(s).strip().upper().replace(" ", "")
    if s in ALIASES:
        return ALIASES[s]
    if s in CRYPTO:
        return CRYPTO[s] + "-USD"
    if s.endswith("INR") and s[:-3] in CRYPTO:      # BTCINR -> BTC-INR
        return CRYPTO[s[:-3]] + "-INR"
    if s.endswith("USDT") and s[:-4] in CRYPTO:     # BTCUSDT -> BTC-USD
        return CRYPTO[s[:-4]] + "-USD"
    if is_crypto(s):
        return s
    if s.startswith("^") or s.endswith(".NS") or s.endswith(".BO"):
        return s
    return s + ".NS"


def hist(sym, period="1y", interval="1d"):
    for _ in range(2):
        try:
            df = yf.download(sym, period=period, interval=interval, progress=False, auto_adjust=True)
            if df is None or df.empty:
                continue
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)
            df = df.rename(columns=str.lower)
            return df.dropna(subset=["close"])
        except Exception as e:
            print("hist error", sym, e)
    return None


def r2(x):
    return None if x is None or pd.isna(x) else round(float(x), 2)


def get_stock_quote(symbol):
    sym = norm_symbol(symbol)
    df = hist(sym, "1y")
    if df is None or len(df) < 2:
        return {"error": f"{symbol} ka data nahi mila. Symbol sahi hai? (jaise RELIANCE, TCS)"}
    last, prev = df.iloc[-1], df.iloc[-2]
    vol_avg = df["volume"].tail(20).mean() if "volume" in df else 0
    return {
        "symbol": sym, "as_of": str(df.index[-1])[:16], "price": r2(last["close"]),
        "prev_close": r2(prev["close"]),
        "change_pct": r2((last["close"] - prev["close"]) / prev["close"] * 100),
        "day_high": r2(last["high"]), "day_low": r2(last["low"]),
        "week52_high": r2(df["high"].max()), "week52_low": r2(df["low"].min()),
        "volume": int(last.get("volume", 0) or 0),
        "volume_vs_20d_avg": r2(last["volume"] / vol_avg) if vol_avg else None,
        "note": "Yahoo data hai, thoda delay ho sakta hai.",
    }


def get_technical_analysis(symbol):
    sym = norm_symbol(symbol)
    df = hist(sym, "2y")
    if df is None or len(df) < 60:
        return {"error": f"{symbol} ka kaafi data nahi mila."}
    c = df["close"]
    ema = lambda n: c.ewm(span=n, adjust=False).mean()
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    rsi = 100 - 100 / (1 + up / dn.replace(0, np.nan))
    macd = ema(12) - ema(26)
    sig = macd.ewm(span=9, adjust=False).mean()
    pc = c.shift()
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / 14, adjust=False).mean()
    x = c.iloc[-1]
    e20, e50 = ema(20).iloc[-1], ema(50).iloc[-1]
    e200 = ema(200).iloc[-1] if len(df) >= 200 else None
    a = float(atr.iloc[-1])
    sup, res = float(df["low"].tail(20).min()), float(df["high"].tail(20).max())
    if x > e50 and e20 > e50:
        trend = "UPTREND"
    elif x < e50 and e20 < e50:
        trend = "DOWNTREND"
    else:
        trend = "SIDEWAYS/MIXED"
    sl = x - 1.5 * a
    risk = x - sl
    vol_avg = df["volume"].tail(20).mean() if "volume" in df else 0
    return {
        "symbol": sym, "as_of": str(df.index[-1])[:10], "price": r2(x), "trend": trend,
        "ema20": r2(e20), "ema50": r2(e50), "ema200": r2(e200), "rsi14": r2(rsi.iloc[-1]),
        "macd_bullish": bool(macd.iloc[-1] > sig.iloc[-1]), "atr14": r2(a),
        "support_20d": r2(sup), "resistance_20d": r2(res),
        "volume_vs_20d_avg": r2(df["volume"].iloc[-1] / vol_avg) if vol_avg else None,
        "example_long_plan": {"entry": r2(x), "stop_loss_1.5xATR": r2(sl),
                              "target_1_2_RR": r2(x + 2 * risk), "target_1_3_RR": r2(x + 3 * risk)},
        "note": "Example plan sirf ATR rule se hai, advice nahi.",
    }


def get_fundamentals(symbol):
    sym = norm_symbol(symbol)
    try:
        i = yf.Ticker(sym).info
        keys = ["longName", "sector", "industry", "marketCap", "trailingPE", "forwardPE", "priceToBook",
                "trailingEps", "returnOnEquity", "debtToEquity", "dividendYield", "profitMargins",
                "revenueGrowth", "fiftyTwoWeekHigh", "fiftyTwoWeekLow"]
        out = {k: i.get(k) for k in keys if i.get(k) is not None}
        return out or {"error": "Fundamental data nahi mila (Yahoo par available nahi)."}
    except Exception as e:
        return {"error": f"Fundamental data nahi mila: {e}"}


def get_market_overview():
    out = {}
    for name, s in [("NIFTY 50", "^NSEI"), ("BANK NIFTY", "^NSEBANK"), ("SENSEX", "^BSESN"),
                    ("INDIA VIX", "^INDIAVIX")]:
        df = hist(s, "1mo")
        if df is not None and len(df) >= 2:
            l, p = df["close"].iloc[-1], df["close"].iloc[-2]
            out[name] = {"level": r2(l), "change_pct": r2((l - p) / p * 100), "as_of": str(df.index[-1])[:10]}
        else:
            out[name] = {"error": "data nahi mila"}
    return out


def get_news(query="", count=8):
    """Google News RSS se taaza headlines (duniya/India/koi bhi topic)."""
    try:
        count = max(1, min(int(count or 8), 10))
        q = str(query or "").strip()
        if q:
            url = "https://news.google.com/rss/search"
            params = {"q": q + " when:3d", "hl": "en-IN", "gl": "IN", "ceid": "IN:en"}
        else:
            url = "https://news.google.com/rss"
            params = {"hl": "en-IN", "gl": "IN", "ceid": "IN:en"}
        r = requests.get(url, params=params, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
        if r.status_code != 200:
            return {"error": f"News nahi mili (status {r.status_code})."}
        items = []
        for it in ET.fromstring(r.content).iter("item"):
            src = it.find("source")
            items.append({"headline": (it.findtext("title") or "").strip(),
                          "source": src.text if src is not None else "",
                          "published": (it.findtext("pubDate") or "")[:25]})
            if len(items) >= count:
                break
        if not items:
            return {"error": "Is topic par taaza khabar nahi mili."}
        return {"query": q or "top headlines", "headlines": items,
                "note": "Sirf headlines hain, poori khabar nahi. Verify karne ke liye original source dekhein."}
    except Exception as e:
        return {"error": f"News nahi mili: {e}"}


def search_jobs(query="", count=8):
    """Remotive (free API) se remote jobs. Zyada tar tech/remote global jobs."""
    try:
        count = max(1, min(int(count or 8), 10))
        r = requests.get("https://remotive.com/api/remote-jobs",
                         params={"search": str(query or "").strip(), "limit": count}, timeout=20,
                         headers={"User-Agent": "Mozilla/5.0"})
        if r.status_code != 200:
            return {"error": f"Jobs nahi mile (status {r.status_code})."}
        jobs = []
        for j in (r.json().get("jobs") or [])[:count]:
            jobs.append({"title": j.get("title"), "company": j.get("company_name"),
                         "location": j.get("candidate_required_location"), "type": j.get("job_type"),
                         "salary": j.get("salary") or "nahi bataya", "posted": (j.get("publication_date") or "")[:10],
                         "link": j.get("url")})
        if not jobs:
            return {"error": "Is search par remote job nahi mili. Alag keyword try karein."}
        return {"query": query, "jobs": jobs, "source": "Remotive (remote jobs, zyada tar tech/global)",
                "note": "Apply se pehle company verify karein. Asli job mein kabhi registration fee nahi lagti."}
    except Exception as e:
        return {"error": f"Jobs nahi mile: {e}"}


def get_crypto_overview():
    out = {}
    for name in ["BTC", "ETH", "BNB", "SOL", "XRP", "DOGE"]:
        sym = name + "-USD"
        df = hist(sym, "1mo")
        if df is not None and len(df) >= 2:
            l, p = df["close"].iloc[-1], df["close"].iloc[-2]
            out[name] = {"price_usd": r2(l), "change_24h_pct": r2((l - p) / p * 100)}
        else:
            out[name] = {"error": "data nahi mila"}
    inr = hist("BTC-INR", "5d")
    if inr is not None and len(inr):
        out["BTC_in_INR"] = r2(inr["close"].iloc[-1])
    return out


def calc_position_size(capital, risk_percent, entry, stop_loss):
    try:
        capital, risk_percent, entry, stop_loss = map(float, (capital, risk_percent, entry, stop_loss))
        per_share = abs(entry - stop_loss)
        if per_share <= 0:
            return {"error": "Entry aur stop loss alag hone chahiye."}
        max_loss = capital * risk_percent / 100
        qty = int(max_loss // per_share)
        return {"max_loss_rupees": round(max_loss, 2), "risk_per_share": round(per_share, 2),
                "quantity": qty, "capital_needed": round(qty * entry, 2),
                "capital_ok": qty * entry <= capital}
    except Exception as e:
        return {"error": str(e)}


TOOLS = {
    "get_stock_quote": get_stock_quote, "get_technical_analysis": get_technical_analysis,
    "get_fundamentals": get_fundamentals, "get_market_overview": get_market_overview,
    "get_crypto_overview": get_crypto_overview, "get_news": get_news, "search_jobs": search_jobs,
    "calc_position_size": calc_position_size,
}
SYM = {"type": "STRING", "description": "NSE symbol (RELIANCE, TCS, NIFTY, BANKNIFTY) ya crypto (BTC, ETH, SOL, XRP, BTC-INR)"}
DECLS = [
    {"name": "get_stock_quote", "description": "Stock/index ka live-ish price, change %, day high/low, 52-week range, volume.",
     "parameters": {"type": "OBJECT", "properties": {"symbol": SYM}, "required": ["symbol"]}},
    {"name": "get_technical_analysis", "description": "EMA20/50/200, RSI, MACD, ATR, support/resistance, trend, example SL/target plan.",
     "parameters": {"type": "OBJECT", "properties": {"symbol": SYM}, "required": ["symbol"]}},
    {"name": "get_fundamentals", "description": "PE, EPS, ROE, debt/equity, market cap, margins, sector.",
     "parameters": {"type": "OBJECT", "properties": {"symbol": SYM}, "required": ["symbol"]}},
    {"name": "get_market_overview", "description": "Nifty, Bank Nifty, Sensex, India VIX ka level aur change.",
     "parameters": {"type": "OBJECT", "properties": {}}},
    {"name": "get_news", "description": "Taaza khabar/headlines: duniya, India, share market, crypto, koi bhi topic. query khali ho to top headlines.",
     "parameters": {"type": "OBJECT", "properties": {
         "query": {"type": "STRING", "description": "topic jaise 'Nifty', 'Bitcoin', 'Iran', 'RBI policy'; khali = top news"},
         "count": {"type": "NUMBER", "description": "kitni headlines (max 10)"}}}},
    {"name": "search_jobs", "description": "Live remote job listings (tech/global) keyword se, jaise python, designer, marketing. India sarkari naukri ke liye get_news use karo.",
     "parameters": {"type": "OBJECT", "properties": {
         "query": {"type": "STRING", "description": "job keyword jaise python, data analyst, sales"},
         "count": {"type": "NUMBER", "description": "kitni jobs (max 10)"}}}},
    {"name": "get_crypto_overview", "description": "Top crypto (BTC, ETH, BNB, SOL, XRP, DOGE) ka USD price aur 24h change.",
     "parameters": {"type": "OBJECT", "properties": {}}},
    {"name": "calc_position_size", "description": "Capital aur risk % se kitne shares lene hain.",
     "parameters": {"type": "OBJECT", "properties": {
         "capital": {"type": "NUMBER"}, "risk_percent": {"type": "NUMBER"},
         "entry": {"type": "NUMBER"}, "stop_loss": {"type": "NUMBER"}},
         "required": ["capital", "risk_percent", "entry", "stop_loss"]}},
]

# ============================ GEMINI ============================
def gemini_call(payload):
    last_err = "koi model nahi chala"
    for model in MODELS:
        for attempt in range(2):
            try:
                r = requests.post(GEM.format(model=model), json=payload, timeout=60,
                                  headers={"x-goog-api-key": GEMINI_KEY, "Content-Type": "application/json"})
                if r.status_code == 200:
                    return r.json()
                last_err = f"{model}: {r.status_code} {r.text[:160]}"
                print("Gemini error:", last_err)
                if r.status_code in (429, 500, 503) and attempt == 0:
                    time.sleep(3)
                    continue
                break
            except Exception as e:
                last_err = f"{model}: {e}"
                print("Gemini exception:", last_err)
                break
    raise RuntimeError(last_err)


def ask_gemini(history):
    contents = list(history)
    for _ in range(6):  # tool loop
        today = time.strftime("%A, %d %B %Y, %H:%M", time.gmtime(time.time() + 19800))
        data = gemini_call({"system_instruction": {"parts": [{"text": SYSTEM + f"\nAaj ki date/time (IST): {today}"}]},
                            "contents": contents, "tools": [{"functionDeclarations": DECLS}],
                            "generationConfig": {"temperature": 0.4}})
        cands = data.get("candidates") or []
        if not cands or "content" not in cands[0]:
            return "Is sawal ka jawab nahi ban paya. Dobara alag tarah se poochiye."
        content = cands[0]["content"]
        parts = content.get("parts", [])
        calls = [p["functionCall"] for p in parts if "functionCall" in p]
        if not calls:
            text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
            return text or "Jawab khali aaya, dobara poochiye."
        contents.append(content)  # model ka content jaisa hai waisa (signatures ke saath)
        resp_parts = []
        for fc in calls:
            fn = TOOLS.get(fc["name"])
            try:
                result = fn(**(fc.get("args") or {})) if fn else {"error": "tool nahi mila"}
            except Exception as e:
                result = {"error": str(e)}
            resp_parts.append({"functionResponse": {"name": fc["name"], "response": {"result": result}}})
        contents.append({"role": "user", "parts": resp_parts})
    return "Data nikalne mein dikkat aayi, thodi der baad try karein."


# ============================ TELEGRAM ============================
HIST = {}          # chat_id -> list of contents (sirf text)
MAX_TURNS = 8


def tg(method, **kw):
    try:
        r = requests.post(f"{TG}/{method}", json=kw, timeout=40)
        return r.json()
    except Exception as e:
        print("TG error:", method, e)
        return {}


def send(chat_id, text):
    text = text or "..."
    for i in range(0, len(text), 3800):
        tg("sendMessage", chat_id=chat_id, text=text[i:i + 3800])


def fmt_quote(q):
    if "error" in q:
        return "❌ " + q["error"]
    arrow = "🟢" if (q["change_pct"] or 0) >= 0 else "🔴"
    return (f"{arrow} {q['symbol']}\nPrice: {cur(q['symbol'])}{q['price']} ({q['change_pct']}%)\n"
            f"Day: {q['day_low']} - {q['day_high']}\n52W: {q['week52_low']} - {q['week52_high']}\n"
            f"Volume: {q['volume']:,} ({q['volume_vs_20d_avg']}x avg)\n{q['note']}")


def fmt_ta(t):
    if "error" in t:
        return "❌ " + t["error"]
    p = t["example_long_plan"]
    return (f"📊 {t['symbol']} | {t['as_of']}\nPrice: {cur(t['symbol'])}{t['price']} | Trend: {t['trend']}\n"
            f"EMA20 {t['ema20']} | EMA50 {t['ema50']} | EMA200 {t['ema200']}\n"
            f"RSI {t['rsi14']} | MACD bullish: {'Haan' if t['macd_bullish'] else 'Nahi'} | ATR {t['atr14']}\n"
            f"Support {t['support_20d']} | Resistance {t['resistance_20d']}\n\n"
            f"Example plan (sirf ATR rule):\nEntry ~{p['entry']} | SL {p['stop_loss_1.5xATR']}\n"
            f"Target 1:2 = {p['target_1_2_RR']} | 1:3 = {p['target_1_3_RR']}\n"
            f"⚠️ Educational hai, advice nahi. SL zaroor lagayein.")


def fmt_market(m):
    lines = ["🌐 MARKET OVERVIEW"]
    for k, v in m.items():
        if "error" in v:
            lines.append(f"{k}: data nahi")
        else:
            lines.append(f"{'🟢' if v['change_pct'] >= 0 else '🔴'} {k}: {v['level']} ({v['change_pct']}%)")
    return "\n".join(lines)


def fmt_crypto(m):
    lines = ["🪙 CRYPTO (24 ghante ka change)"]
    for k, v in m.items():
        if k == "BTC_in_INR":
            lines.append(f"BTC ≈ ₹{v:,.0f}")
        elif "error" in v:
            lines.append(f"{k}: data nahi")
        else:
            lines.append(f"{'🟢' if v['change_24h_pct'] >= 0 else '🔴'} {k}: ${v['price_usd']:,} ({v['change_24h_pct']}%)")
    return "\n".join(lines)


HELP = ("👋 Main JS Guru hoon. Koi bhi sawal poochho, ya chart/screenshot bhejo.\n\n"
        "Example:\n• RELIANCE ka analysis karo\n• Swing trading mein stop loss kaise lagate hain?\n"
        "• 50000 capital, 2% risk, entry 500 SL 480, kitne shares?\n• Aaj market kaisa hai?\n\n"
        "Shortcuts (turant jawab):\n/price TCS\n/analyze INFY\n/price BTC\n/analyze ETH\n/market\n/crypto\n/news (ya /news Iran)\n/jobs python\n/alerts (auto signal on/off)\nPDF ya screenshot bhejo\n/reset (nayi baat shuru)")


def handle(chat_id, text):
    t = text.strip()
    cmd, _, arg = t.partition(" ")
    cmd = cmd.lower().split("@")[0]
    if cmd in ("/start", "/help"):
        return send(chat_id, HELP)
    if cmd == "/reset":
        HIST.pop(chat_id, None)
        return send(chat_id, "✅ Nayi baat shuru. Poochiye.")
    if cmd == "/market":
        return send(chat_id, fmt_market(get_market_overview()))
    if cmd == "/jobs":
        j = search_jobs(arg.strip(), 8)
        if "error" in j:
            return send(chat_id, "❌ " + j["error"])
        lines = [f"💼 JOBS: {arg.strip() or 'latest'}"]
        for x in j["jobs"]:
            lines.append(f"• {x['title']} - {x['company']} ({x['location']})\n  {x['link']}")
        lines.append("⚠️ Apply se pehle company verify karein. Asli job mein fee nahi lagti.")
        return send(chat_id, "\n".join(lines))
    if cmd == "/alerts":
        a = arg.strip().lower()
        if a in ("on", "off"):
            ALERTS["on"] = a == "on"
        return send(chat_id, f"🔔 Auto signal alerts: {'ON' if ALERTS['on'] else 'OFF'}\n"
                             "Market hours mein har 15 min scan, aur shaam 6 baje swing report.\n"
                             "Badalne ke liye: /alerts on  ya  /alerts off")
    if cmd == "/news":
        n = get_news(arg.strip(), 8)
        if "error" in n:
            return send(chat_id, "❌ " + n["error"])
        lines = [f"📰 {n['query'].upper()}"] + [f"• {h['headline']}" for h in n["headlines"]]
        return send(chat_id, "\n".join(lines))
    if cmd == "/crypto":
        return send(chat_id, fmt_crypto(get_crypto_overview()))
    if cmd in ("/price", "/analyze"):
        if not arg.strip():
            return send(chat_id, f"Aise likho: {cmd} RELIANCE")
        if cmd == "/price":
            return send(chat_id, fmt_quote(get_stock_quote(arg.strip())))
        return send(chat_id, fmt_ta(get_technical_analysis(arg.strip())))

    h = HIST.setdefault(chat_id, [])
    h.append({"role": "user", "parts": [{"text": t}]})
    try:
        answer = ask_gemini(h)
    except Exception as e:
        print("ask_gemini failed:", e)
        h.pop()
        return send(chat_id, "⚠️ AI abhi busy hai ya limit khatam. Thodi der baad try karein.\n"
                             "Tab tak /price, /analyze, /market chalenge.")
    h.append({"role": "model", "parts": [{"text": answer}]})
    del h[:-MAX_TURNS * 2]
    send(chat_id, answer)


DEFAULT_IMG_PROMPT = ("Is screenshot ko dekho aur poora samjhao: kya dikh raha hai (instrument, timeframe, trend, "
                      "candles/patterns, indicators, support-resistance, volume). Phir example entry, stop loss, "
                      "target, risk-reward, aur kya confirm karna chahiye. Scenario batao, pakka prediction nahi.")


def download_image(file_id):
    info = tg("getFile", file_id=file_id)
    path = (info.get("result") or {}).get("file_path")
    if not path:
        return None, None
    r = requests.get(f"https://api.telegram.org/file/bot{TG_TOKEN}/{path}", timeout=60)
    if r.status_code != 200 or len(r.content) > 15 * 1024 * 1024:
        return None, None
    low = path.lower()
    mime = ("application/pdf" if low.endswith(".pdf") else "image/png" if low.endswith(".png")
            else "image/webp" if low.endswith(".webp") else "image/jpeg")
    return base64.b64encode(r.content).decode(), mime


DEFAULT_PDF_PROMPT = ("Is PDF ko padho aur batao: ye kis baare mein hai, main points, zaroori numbers/dates, "
                      "risks ya dhyan dene wali baatein, aur aakhir mein short summary.")


def handle_image(chat_id, file_id, caption, is_pdf=False):
    b64, mime = download_image(file_id)
    if not b64:
        return send(chat_id, "❌ File download nahi ho paayi. Dobara bhejiye (15MB se chhoti).")
    if is_pdf:
        mime = "application/pdf"
    prompt = (caption or "").strip() or (DEFAULT_PDF_PROMPT if is_pdf else DEFAULT_IMG_PROMPT)
    h = HIST.setdefault(chat_id, [])
    msg = {"role": "user", "parts": [{"inlineData": {"mimeType": mime, "data": b64}}, {"text": prompt}]}
    try:
        answer = ask_gemini(h + [msg])
    except Exception as e:
        print("image ask failed:", e)
        return send(chat_id, "⚠️ AI abhi busy hai ya limit khatam. Thodi der baad screenshot dobara bhejein.")
    h.append({"role": "user", "parts": [{"text": ("[PDF bheja] " if is_pdf else "[Screenshot bheja] ") + prompt}]})
    h.append({"role": "model", "parts": [{"text": answer}]})
    del h[:-MAX_TURNS * 2]
    send(chat_id, answer)


def process_message(m):
    chat = (m.get("chat") or {}).get("id")
    if chat is None:
        return
    text, caption = m.get("text"), m.get("caption")
    file_id, is_pdf = None, False
    doc_mime = (m.get("document") or {}).get("mime_type", "")
    if m.get("photo"):
        file_id = m["photo"][-1]["file_id"]               # sabse badi photo
    elif doc_mime.startswith("image/"):
        file_id = m["document"]["file_id"]
    elif doc_mime == "application/pdf":
        file_id, is_pdf = m["document"]["file_id"], True
    if not text and not file_id:
        return
    if str(chat) not in ALLOWED:
        return send(chat, f"🔒 Ye private bot hai. Aapki ID: {chat}")
    tg("sendChatAction", chat_id=chat, action="typing")
    if file_id:
        handle_image(chat, file_id, caption, is_pdf)
    else:
        handle(chat, text)


def poll_loop():
    tg("deleteWebhook")
    offset = None
    print("Polling shuru, allowed:", ALLOWED, "models:", MODELS)
    while True:
        try:
            r = requests.post(f"{TG}/getUpdates", json={"timeout": 30, "offset": offset,
                              "allowed_updates": ["message"]}, timeout=45)
            if r.status_code == 409:      # dusra instance chal raha hai
                time.sleep(5)
                continue
            for u in r.json().get("result", []):
                offset = u["update_id"] + 1
                m = u.get("message") or {}
                try:
                    process_message(m)
                except Exception:
                    print(traceback.format_exc())
                    cid = (m.get("chat") or {}).get("id")
                    if cid is not None:
                        send(cid, "⚠️ Kuch gadbad hui, dobara try karein.")
        except Exception as e:
            print("poll error:", e)
            time.sleep(5)


ALERTS = {"on": os.getenv("ALERTS", "on").strip().lower() != "off"}


def scheduler_tick(b, state, ist):
    """Market hours mein har 15 min scan; shaam 6 ke baad EOD swing report."""
    if ist.weekday() >= 5:
        return
    today, mins = ist.strftime("%Y-%m-%d"), ist.hour * 60 + ist.minute
    if b.is_market_open() and mins >= 9 * 60 + 30:
        slot = f"{today}-{mins // 15}"
        if state.get("slot") != slot:
            state["slot"] = slot
            vix, _, mult, trend = b.get_market_pulse()
            b.scan_options(state, vix, mult, trend, today)
            b.scan_fast_stocks(state, mult, trend)
    elif 18 * 60 <= mins <= 23 * 60 and state.get("eod_date") != today:
        state["eod_date"] = today
        b.run_eod(state, today)
    b.save_state(state)


def scheduler_loop():
    try:
        import bot as b
    except Exception as e:
        print("Alerts band: bot.py nahi mila:", e)
        return
    state = b.load_state()
    print("Alert scheduler shuru")
    while True:
        try:
            if ALERTS["on"]:
                scheduler_tick(b, state, b.get_ist_now())
        except Exception:
            print(traceback.format_exc())
        time.sleep(30)


app = Flask(__name__)


@app.route("/")
@app.route("/health")
def health():
    return "JS Guru chal raha hai ✅"


if __name__ == "__main__":
    if not TG_TOKEN or not GEMINI_KEY:
        print("TELEGRAM_TOKEN ya GEMINI_API_KEY set nahi hai!")
    threading.Thread(target=poll_loop, daemon=True).start()
    threading.Thread(target=scheduler_loop, daemon=True).start()
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 10000)), threaded=True)
