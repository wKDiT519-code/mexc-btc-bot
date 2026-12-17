"""G_POWER Backtest V9.6.1 PROTOTYPE - Breakout+Retest 1h (Backtest อย่างเดียว ไม่แตะตัวจริง)
รันใน Render Shell: python backtest_G_POWER_V96.py --days 30
จุดเข้าใหม่:
- Bias 1h: EMA12>EMA36 และราคา>EMA36 = มอง LONG / กลับกัน SHORT (ไม่มี Dow4h ประตูแข็ง ไม่มี Wave Quota)
- BOS: แท่ง 1h ที่ปิดแล้ว ปิดทะลุ Swing High/Low ล่าสุดที่ยืนยันแล้ว
- Retest: ภายใน 12 ชม. ราคาย่อกลับมาแตะระดับที่เบรก ไม่ปิดหลุดกลับเกิน 0.3%
- Trigger: Pattern 15m ตรงทิศ + DI ฝั่งเข้าชนะ
- SL ใต้/เหนือจุด Retest (ขั้นต่ำ BTC0.4% GOLD0.3% สูงสุดตาม config เดิม) TP = 2R คงที่
"""
import ccxt, pandas as pd, json, sys, time
from pathlib import Path
from strategy_G_POWER import Strategy_G_Power

DATA_DIR = Path("/data") if Path("/data").exists() else Path("/tmp")
DATA_DIR.mkdir(parents=True, exist_ok=True)
SYMBOLS = {"btc": "BTC/USDT:USDT", "gold": "PAXG/USDT:USDT"}

def fetch_klines(symbol, days=30):
    cache = DATA_DIR / f"klines_{symbol}_15m.json"
    ex = ccxt.mexc({"enableRateLimit": True})
    limit = 1000; need = days * 96
    since = int((time.time() - (days + 1) * 86400) * 1000)
    all_rows = []
    if cache.exists():
        try:
            cached = json.loads(cache.read_text())
            # ใช้ cache ได้เฉพาะเมื่อมันย้อนไปถึงวันที่ต้องการจริง
            if cached and cached[0][0] <= since:
                all_rows = [r for r in cached if r[0] >= since]
                since = all_rows[-1][0] + 1 if all_rows else since
        except Exception:
            all_rows = []
    while len(all_rows) < need:
        ohlcv = ex.fetch_ohlcv(SYMBOLS[symbol], "15m", limit=limit, since=since)
        if not ohlcv: break
        if all_rows and ohlcv[0][0] <= all_rows[-1][0]:
            ohlcv = [r for r in ohlcv if r[0] > all_rows[-1][0]]
            if not ohlcv: break
        all_rows.extend(ohlcv); since = all_rows[-1][0] + 1
        if len(ohlcv) < limit: break
    all_rows = all_rows[-need:]
    cache.write_text(json.dumps(all_rows))
    df = pd.DataFrame(all_rows, columns=["ts","open","high","low","close","volume"])
    df["time"] = pd.to_datetime(df["ts"], unit="ms")
    print(f"  data {symbol}: {len(df)} แท่ง {df['time'].iloc[0]} ถึง {df['time'].iloc[-1]}")
    return df

def resample_tf(df_15m, tf="1h"):
    df = df_15m.copy().set_index("time")
    return df.resample("1h").agg({"open":"first","high":"max","low":"min","close":"last","volume":"sum"}).dropna().reset_index()

def run_bt(symbol, days=30, capital=40.0):
    st = Strategy_G_Power(symbol); c = st.config
    df = st.add_indicators(fetch_klines(symbol, days))
    df_1h = st.add_indicators(resample_tf(df))
    swings = st.detect_swings(df_1h)
    lookback = c.get("swing_lookback", 5)
    tol = 0.0015           # แตะระดับ Retest ใน 0.15%
    invalid = 0.003        # ปิดหลุดกลับเกิน 0.3% = ยกเลิก
    expiry_bars = 12       # รอ Retest ไม่เกิน 12 แท่ง 1h
    bal = capital; trades = []; pos = None
    pending = None         # {side, level, bos_idx, expire_idx}
    last_bos_checked = -1
    used_levels = set()
    times_1h = list(df_1h["time"])
    for i in range(2, len(df)):
        curr = df.iloc[i]; price = float(curr["close"]); t = curr["time"]
        # แท่ง 1h ล่าสุดที่ปิดแล้ว: เวลาเริ่มแท่ง + 1 ชม. <= เวลาปิดแท่ง 15m ปัจจุบัน
        idx_1h = -1
        for k, tt in enumerate(times_1h):
            if tt + pd.Timedelta(hours=1) <= t + pd.Timedelta(minutes=15): idx_1h = k
            else: break
        if idx_1h < 10: continue
        # --- ออก ---
        if pos:
            hit_sl = price <= pos["sl"] if pos["side"]=="LONG" else price >= pos["sl"]
            hit_tp = price >= pos["tp"] if pos["side"]=="LONG" else price <= pos["tp"]
            if hit_sl or hit_tp:
                pnl_pct = (price-pos["entry"])/pos["entry"] if pos["side"]=="LONG" else (pos["entry"]-price)/pos["entry"]
                sl_pct = abs(pos["entry"]-pos["sl"])/pos["entry"]
                pnl = bal * 0.02 * (pnl_pct / max(sl_pct, c.get("sl_pct_min", 0.004)))
                bal += pnl
                trades.append({"symbol":symbol,"side":pos["side"],"wave":"BOS","entry":pos["entry"],"exit":price,
                               "exit_reason":"SL" if hit_sl else "TP","pnl_usd":round(pnl,2),"bal":round(bal,2),
                               "time":str(t),"sl":pos["sl"],"tp":pos["tp"],"level":pos["level"]})
                pos = None
            continue
        # --- หา BOS จากแท่ง 1h ที่เพิ่งปิด ---
        if idx_1h > last_bos_checked:
            last_bos_checked = idx_1h
            bar = df_1h.iloc[idx_1h]; prev_bar = df_1h.iloc[idx_1h-1]
            confirmed = [s for s in swings if s["idx"] + lookback <= idx_1h]
            highs = [s for s in confirmed if s["type"]=="H"]
            lows = [s for s in confirmed if s["type"]=="L"]
            bias_up = float(bar["ema_fast"]) > float(bar["ema_slow"]) and float(bar["close"]) > float(bar["ema_slow"])
            bias_dn = float(bar["ema_fast"]) < float(bar["ema_slow"]) and float(bar["close"]) < float(bar["ema_slow"])
            if bias_up and highs:
                lvl = highs[-1]["price"]
                if float(prev_bar["close"]) <= lvl < float(bar["close"]) and round(lvl,1) not in used_levels:
                    pending = {"side":"LONG","level":lvl,"bos_idx":idx_1h,"expire_idx":idx_1h+expiry_bars}
            elif bias_dn and lows:
                lvl = lows[-1]["price"]
                if float(prev_bar["close"]) >= lvl > float(bar["close"]) and round(lvl,1) not in used_levels:
                    pending = {"side":"SHORT","level":lvl,"bos_idx":idx_1h,"expire_idx":idx_1h+expiry_bars}
        if not pending: continue
        if idx_1h > pending["expire_idx"]:
            pending = None; continue
        side = pending["side"]; lvl = pending["level"]
        # ปิดหลุดกลับ = โครงสร้างพัง ยกเลิก
        if side=="LONG" and price < lvl*(1-invalid): pending = None; continue
        if side=="SHORT" and price > lvl*(1+invalid): pending = None; continue
        # ต้องย่อกลับมาแตะระดับ
        touched = float(curr["low"]) <= lvl*(1+tol) if side=="LONG" else float(curr["high"]) >= lvl*(1-tol)
        if not touched: continue
        pat = st.check_pattern_15m(df, i)
        if side=="LONG" and pat not in ("PIN_BULL","ENG_BULL"): continue
        if side=="SHORT" and pat not in ("PIN_BEAR","ENG_BEAR"): continue
        pdi = float(curr["plus_di"]); mdi = float(curr["minus_di"])
        if side=="LONG" and not pdi > mdi: continue
        if side=="SHORT" and not mdi > pdi: continue
        # SL จากจุด Retest
        recent = df.iloc[max(0,i-8):i+1]
        if side=="LONG":
            sl = min(float(recent["low"].min()), lvl) * (1-0.001)
            if (price-sl)/price < c.get("sl_pct_min",0.004): sl = price*(1-c.get("sl_pct_min",0.004))
            if (price-sl)/price > c["sl_pct_max"]: pending=None; continue
            tp = price + 2*(price-sl)
        else:
            sl = max(float(recent["high"].max()), lvl) * (1+0.001)
            if (sl-price)/price < c.get("sl_pct_min",0.004): sl = price*(1+c.get("sl_pct_min",0.004))
            if (sl-price)/price > c["sl_pct_max"]: pending=None; continue
            tp = price - 2*(sl-price)
        used_levels.add(round(lvl,1))
        pos = {"side":side,"entry":price,"sl":float(sl),"tp":float(tp),"level":lvl,"pattern":pat}
        pending = None
    wins=[t for t in trades if t["pnl_usd"]>0]; losses=[t for t in trades if t["pnl_usd"]<=0]
    total=sum(t["pnl_usd"] for t in trades)
    return {"symbol":symbol,"days":days,"capital_start":capital,"capital_end":round(bal,2),
            "total_pnl":round(total,2),"trades":len(trades),"wins":len(wins),"losses":len(losses),
            "winrate_pct":round(len(wins)/len(trades)*100,1) if trades else 0,
            "avg_win":round(sum(t["pnl_usd"] for t in wins)/len(wins),2) if wins else 0,
            "avg_loss":round(sum(t["pnl_usd"] for t in losses)/len(losses),2) if losses else 0,
            "profit_factor":round(abs(sum(t["pnl_usd"] for t in wins)/sum(t["pnl_usd"] for t in losses)),2) if losses and sum(t["pnl_usd"] for t in losses)!=0 else 0,
            "config":{"version":"V9.6 BOS-RETEST PROTOTYPE"},"trade_list":trades}

if __name__ == "__main__":
    days = int(sys.argv[sys.argv.index("--days")+1]) if "--days" in sys.argv else 30
    out={}
    for sym in ["btc","gold"]:
        print(f"BT {sym} {days} วัน V9.6 BOS-RETEST...")
        r = run_bt(sym, days); out[sym]=r
        print(f"  {sym}: {r['trades']} ไม้ Win {r['winrate_pct']}% PnL ${r['total_pnl']:+.2f} ทุน ${r['capital_start']} -> ${r['capital_end']} PF {r['profit_factor']}")
        for n,tr in enumerate(r["trade_list"],1):
            print(f"  {n:2d}. {tr['side']:5s} lvl {tr['level']:.1f} {tr['entry']:.1f}->{tr['exit']:.1f} {tr['exit_reason']} ${tr['pnl_usd']:+.2f} {tr['time']}")
    (DATA_DIR/"bt_results_v96.json").write_text(json.dumps(out,indent=2,ensure_ascii=False))
    try:
        import os, requests
        tok=os.getenv("TELEGRAM_BOT_TOKEN",""); chat=os.getenv("TELEGRAM_CHAT_ID","")
        lines=["BT V9.6 BOS-RETEST PROTOTYPE (ยังไม่ใช้จริง)"]
        for sym in ["btc","gold"]:
            r=out[sym]
            lines.append(f"{sym.upper()} {r['days']}วัน: {r['trades']}ไม้ Win {r['winrate_pct']}% PnL ${r['total_pnl']:+.2f} PF {r['profit_factor']}")
            for n,tr in enumerate(r["trade_list"],1):
                lines.append(f"{n}. {tr['side']} {tr['entry']:.1f}->{tr['exit']:.1f} {tr['exit_reason']} ${tr['pnl_usd']:+.2f}")
        if tok and chat: requests.post(f"https://api.telegram.org/bot{tok}/sendMessage",json={"chat_id":chat,"text":"\n".join(lines)},timeout=15)
    except Exception as e: print("send tele err",e)
