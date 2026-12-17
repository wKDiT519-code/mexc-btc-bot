"""
G_POWER V9.4 FAST-15M
เปลี่ยนจุดเข้า จาก EMA36 1h -> EMA36 15m
ตลาดเร็ว เข้าเร็ว ออกเร็ว ช้าอด

คงไว้:
- Wave นับที่ 1h
- Dow ดูที่ 4h
- Quota ต่อ Wave เดิม: W1=3 W2=1 W3=3 W4=1 W5=3 A=1 B=3 C=1
- 1 Pullback = 1 ไม้ ห้ามซ้ำที่ HL/LH เดิม
- ADX BTC>12 GOLD>15 DI>=10

เปลี่ยน:
- ENTRY: แตะ EMA36 ที่ 15m (ไม่ใช่ 1h) + Pin/Engulfing ปิดแท่ง 15m + Volume
- EXIT เร็ว: ถ้า 15m ปิดสวนทางเป็น Engulfing ตรงข้าม ให้ออกก่อน ไม่รอ TP/SL
- SL: โครงสร้าง HL/LH บน 15m Cap BTC 0.8% GOLD 0.6% เท่าเดิม
- TP: Wave3 = 1.618x Wave1 (วัดบน 1h) Wave5/ABC = 1.0x เท่าเดิม แต่เพราะเข้าที่ 15m TP จะถึงไวกว่า
"""

VERSION = "V9.4 FAST-15M"
STRATEGY_NAME = "G_POWER V9.4 FAST-15M"

# --- Config ---
CONFIG = {
    "BTC": {"ADX_MIN": 12, "DI_MIN": 10, "SL_CAP": 0.008, "TP_WAVE3": 1.618, "TP_WAVE5_ABC": 1.0},
    "GOLD": {"ADX_MIN": 15, "DI_MIN": 10, "SL_CAP": 0.006, "TP_WAVE3": 1.618, "TP_WAVE5_ABC": 1.0},  # GOLD = PAXG
    "EMA_FAST_TF": "15m",  # *** เปลี่ยนจาก 1h -> 15m ***
    "EMA_PERIOD": 36,
    "WAVE_TF": "1h",
    "DOW_TF": "4h",
    "PATTERN_TF": "15m",
    "EMA_TOL_PCT": 0.001,  # แตะ EMA ภายใน 0.1% ถือว่าแตะ
    "FAST_EXIT": True,  # ออกเร็วเมื่อ 15m ปิดสวนทาง
}

QUOTA = {"1": 3, "2": 1, "3": 3, "4": 1, "5": 3, "A": 1, "B": 3, "C": 1}

def is_pin_bar(candle):
    # candle: {open, high, low, close}
    o, h, l, c = candle["open"], candle["high"], candle["low"], candle["close"]
    body = abs(c - o)
    upper = h - max(o, c)
    lower = min(o, c) - l
    rng = h - l
    if rng == 0: return None
    if lower > body * 2 and lower > rng * 0.6 and c > o:
        return "BULL_PIN"
    if upper > body * 2 and upper > rng * 0.6 and c < o:
        return "BEAR_PIN"
    return None

def is_engulfing(prev, cur):
    if cur["close"] > cur["open"] and prev["close"] < prev["open"]:
        if cur["open"] <= prev["close"] and cur["close"] >= prev["open"]:
            return "BULL_ENG"
    if cur["close"] < cur["open"] and prev["close"] > prev["open"]:
        if cur["open"] >= prev["close"] and cur["close"] <= prev["open"]:
            return "BEAR_ENG"
    return None

def check_entry(symbol, wave, dow, adx, di_plus, di_minus, ema36_15m, price_15m, prev_15m, cur_15m, volume_ok, used_hl_price):
    """
    คืน (side, reason) หรือ (None, reason)
    side: LONG / SHORT
    wave: '1','2','3','4','5','A','B','C'
    dow: 'UP' / 'DOWN'
    """
    key = "BTC" if "BTC" in symbol else "GOLD"
    cfg = CONFIG[key]

    # 1. Dow ต้องชัด ห้าม UNKNOWN
    if dow not in ("UP", "DOWN"):
        return None, "Dow UNKNOWN ห้ามเข้า"

    # 2. ADX / DI
    if adx < cfg["ADX_MIN"]:
        return None, f"ADX {adx:.1f} < {cfg['ADX_MIN']}"
    if max(di_plus, di_minus) < cfg["DI_MIN"]:
        return None, "DI < 10"

    # 3. ทิศทางตาม Wave + Dow
    # Wave 1,3,5 = ตาม Dow, Wave 2,4 = สวน Dow 1 ไม้, A,C = ตาม Dow ขาลง, B = สวน Dow ขาลง
    long_waves = ["1", "3", "5"]
    short_waves = ["A", "C"]
    counter_long = ["B"]  # B ในขาลง = LONG สวน
    counter_short = ["2", "4"]  # 2,4 ในขาขึ้น = SHORT สวน

    if wave in long_waves:
        side = "LONG" if dow == "UP" else None
        if side is None: return None, f"Wave {wave} ต้องการ Dow UP"
    elif wave in short_waves:
        side = "SHORT" if dow == "DOWN" else None
        if side is None: return None, f"Wave {wave} ต้องการ Dow DOWN"
    elif wave in counter_long:
        side = "LONG" if dow == "DOWN" else None
        if side is None: return None, "Wave B ต้องการ Dow DOWN"
    elif wave in counter_short:
        side = "SHORT" if dow == "UP" else None
        if side is None: return None, "Wave 2/4 ต้องการ Dow UP"
    else:
        return None, f"Wave {wave} ไม่รู้จัก"

    # 4. *** ใหม่: แตะ EMA36 ที่ 15m ***
    if abs(price_15m - ema36_15m) / ema36_15m > CONFIG["EMA_TOL_PCT"]:
        return None, f"ไม่แตะ EMA36 15m price {price_15m:.2f} ema {ema36_15m:.2f}"

    # 5. ห้ามซ้ำที่ HL/LH เดิม (15m)
    if used_hl_price is not None and abs(price_15m - used_hl_price) / used_hl_price < 0.001:
        return None, "ซ้ำ HL เดิม ห้ามเข้า"

    # 6. Pattern 15m ปิดแท่ง + Volume
    if not volume_ok:
        return None, "Volume ไม่ผ่าน"
    pat = is_pin_bar(cur_15m) or is_engulfing(prev_15m, cur_15m)
    if pat is None:
        return None, "Pattern 15m -"

    # 7. Pattern ต้องตรงทิศ
    if side == "LONG" and pat not in ("BULL_PIN", "BULL_ENG"):
        return None, f"Pattern {pat} สวน LONG"
    if side == "SHORT" and pat not in ("BEAR_PIN", "BEAR_ENG"):
        return None, f"Pattern {pat} สวน SHORT"

    # 8. DI ต้องตรงทิศ
    if side == "LONG" and di_plus < di_minus:
        return None, "DI+ < DI- สวน LONG"
    if side == "SHORT" and di_minus < di_plus:
        return None, "DI- < DI+ สวน SHORT"

    return side, f"FAST-15M {side} Wave {wave} Dow {dow} Pat {pat}"

def check_fast_exit(open_side, prev_15m, cur_15m):
    """ออกเร็ว: 15m ปิดสวนทางเป็น Engulfing ตรงข้าม"""
    if not CONFIG["FAST_EXIT"]:
        return False, ""
    pat = is_engulfing(prev_15m, cur_15m)
    if open_side == "LONG" and pat == "BEAR_ENG":
        return True, "FAST-EXIT 15m BEAR_ENG สวน LONG"
    if open_side == "SHORT" and pat == "BULL_ENG":
        return True, "FAST-EXIT 15m BULL_ENG สวน SHORT"
    return False, ""

def calc_tp_sl(side, entry, wave1_size, hl_price, symbol):
    key = "BTC" if "BTC" in symbol else "GOLD"
    cfg = CONFIG[key]
    if side == "LONG":
        # TP ตาม Wave
        # Wave 3 ใช้ 1.618x, อื่นๆ 1.0x - caller ส่ง wave1_size มาแล้ว
        # ที่นี่ใช้สูตรง่าย: TP = entry + wave1_size * mult (mult ถูกเลือกข้างนอก)
        sl = hl_price  # HL บน 15m
    else:
        sl = hl_price  # LH บน 15m
    # Cap SL
    max_sl_dist = entry * cfg["SL_CAP"]
    if abs(entry - sl) > max_sl_dist:
        sl = entry - max_sl_dist if side == "LONG" else entry + max_sl_dist
    return sl
