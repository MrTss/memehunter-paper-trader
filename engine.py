"""Offline paper-trading engine extracted from MemeHunter v10."""
import json
import sqlite3

LAUNCHPADS = {"pump-fun", "meteora-dbc"}
QUOTES = {"So11111111111111111111111111111111111111112",
          "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"}
INITIAL, SIZE, MAX_OPEN = 1000, 15, 2
MAX_WATCH = 26
ESTABLISHED_SLOTS = 8
LIQUIDITY_EXIT = 0.65
DAILY_LOSS_LIMIT = 15
ENTRY_CONFIRMATIONS = 3
EXIT_DRAWDOWN = 0.30
FEE, SLIPPAGE = 0.01, 0.015


def connect(path):
    db = sqlite3.connect(path, timeout=15)
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY, payload TEXT);
        CREATE TABLE IF NOT EXISTS trades (
            ts REAL, mint TEXT, pool TEXT, name TEXT, side TEXT, reason TEXT,
            execution_price REAL, quantity REAL, dollars REAL, pnl REAL);
    """)
    db.execute("INSERT OR IGNORE INTO state VALUES (1,?)", (json.dumps(dict(
        cash=INITIAL, watch={}, positions={}, traded={}, equity=None,
        peak=INITIAL, drawdown=0)),))
    db.commit()
    return db


def load(db):
    return json.loads(db.execute("SELECT payload FROM state WHERE id=1").fetchone()[0])


def market_group(p, now):
    if p["quote"] not in QUOTES or p["mint"] in QUOTES or p["price"] <= 0:
        return None
    age = now - p["created"]
    if age < 0:
        return None
    if p["dex"] in LAUNCHPADS and age <= 1800:
        return "new"
    if p["dex"] == "pump-fun" or (
        p["dex"] in {"pumpswap", "meteora", "meteora-damm-v2"}
        and p["mint"].endswith("pump")
    ):
        return "existing"
    return None


def setup(p, now):
    group = market_group(p, now)
    if not group or now - p["created"] < 120:
        return False
    if group == "existing":
        return (p["liquidity"] >= 10000 and p["volume"] >= 3000
                and 3 <= p["change"] <= 20 and p["buyers"] >= 10
                and p["sells"] >= 5 and p["buys"] >= 1.25 * p["sells"])
    return (p["liquidity"] >= 5000 and p["volume"] >= 2000
            and 3 <= p["change"] <= 30 and p["buyers"] >= 8
            and p["sells"] >= 4 and p["buys"] >= 1.25 * p["sells"])


def surge_setup(p, now):
    return (market_group(p, now) is not None and now - p["created"] >= 120
            and 12 <= p["change"] <= 75 and p["liquidity"] >= 12000
            and p["volume"] >= 6000 and p["buyers"] >= 15
            and p["sells"] >= 6 and p["buys"] >= 1.4 * p["sells"])


def proceeds(p, qty):
    # Reserve is total pool USD, so use half as a rough one-side liquidity estimate.
    impact = qty * p["price"] / max(p["liquidity"] / 2, 1)
    price = p["price"] * (1 - min(0.8, SLIPPAGE + impact))
    return price, price * qty * (1 - FEE)


def update(db, discovered, refreshed, now):
    with db:
        db.execute("BEGIN IMMEDIATE")
        s = load(db)
        positions, watch = s["positions"], s["watch"]
        pools = discovered | refreshed
        risk = s.setdefault("risk", {})
        diagnostics = s.setdefault("diagnostics", {})
        diagnostics.clear()
        def reject(reason):
            diagnostics[reason] = diagnostics.get(reason, 0) + 1
        day = int(now // 86400) * 86400
        pnl_today = db.execute("SELECT COALESCE(SUM(pnl),0) FROM trades WHERE ts>=?", (day,)).fetchone()[0]
        missing = set()
        exits = 0
        for pool, pos in list(positions.items()):
            p = pools.get(pool)
            if not p or p["price"] <= 0 or p["liquidity"] < 300:
                missing.add(pool)
                pos["pending"] = True
                pos["pending_since"] = pos.get("pending_since", now)
                continue
            pos["pending"] = False
            pos.pop("pending_since", None)
            price, dollars = proceeds(p, pos["qty"])
            ratio = dollars / pos["cost"]
            pos["peak"] = max(pos["peak"], ratio)
            pos["last_value"] = dollars
            pos["last_quote"] = now
            pos["liquidity_peak"] = max(pos.get("liquidity_peak", pos.get("liquidity", p["liquidity"])), p["liquidity"])
            reason = ""
            if ratio <= 1 - EXIT_DRAWDOWN:
                reason = "30% stop loss"
            elif ratio <= pos["peak"] * (1 - EXIT_DRAWDOWN):
                reason = "30% trailing stop"
            elif p["liquidity"] <= pos["liquidity_peak"] * LIQUIDITY_EXIT:
                reason = "liquidity drop"
            reason = pos.get("exit_latched", reason)
            if reason:
                # No recent sell is a warning; do not fabricate an execution.
                if p["sells"] < 1:
                    missing.add(pool)
                    pos["pending"] = True
                    pos["pending_since"] = pos.get("pending_since", now)
                    pos["exit_latched"] = reason
                    continue
                pnl = dollars - pos["cost"]
                s["cash"] += dollars
                pnl_today += pnl
                db.execute("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?)",
                           (now, p["mint"], pool, p["name"], "SELL", reason,
                            price, pos["qty"], dollars, pnl))
                if pnl < 0:
                    risk[pos["mint"]] = now + (7 * 86400 if ratio < 0.3 else 86400)
                del positions[pool]
                exits += 1

        # Keep discovery slots available for new observations while preserving staged setups.
        new, existing = [], []
        for pool, p in pools.items():
            group = market_group(p, now)
            if group == "new":
                new.append(pool)
            elif group == "existing":
                existing.append(pool)
        new.sort(key=lambda pool: (surge_setup(pools[pool], now), setup(pools[pool], now),
                                   pools[pool]["created"]), reverse=True)
        existing.sort(key=lambda pool: (surge_setup(pools[pool], now), 
                                        setup(pools[pool], now), pools[pool]["volume"]), reverse=True)
        reserved = existing[:ESTABLISHED_SLOTS]
        fresh = new[:MAX_WATCH - len(reserved)]
        ranked = reserved + fresh + existing[len(reserved):MAX_WATCH - len(fresh)]
        next_watch = {}
        entries = 0
        for pool in sorted(ranked, key=lambda key: surge_setup(pools[key], now), reverse=True):
            p = pools[pool]
            qualifies, surge = setup(p, now), surge_setup(p, now)
            prior = watch.get(pool)
            next_watch[pool] = dict(ts=now, price=p["price"], ready=qualifies, surge=surge,
                                    liquidity=p["liquidity"], volume=p["volume"], streak=0)
            if not (qualifies or surge):
                reject("საწყისი ფილტრი")
                continue
            if not prior or not 15 <= now - prior["ts"] <= 150 or prior["price"] <= 0:
                reject("დადასტურების მოლოდინი")
                next_watch[pool]["streak"] = 1
                continue
            growth = p["price"] / prior["price"]
            stable_liquidity = p["liquidity"] >= prior.get("liquidity", p["liquidity"]) * 0.9
            surge_confirmed = (surge and prior.get("surge") and 1.02 <= growth <= 1.20
                               and p["volume"] >= prior["volume"] * 0.8)
            standard_confirmed = qualifies and prior["ready"] and 1.002 <= growth <= 1.15
            if not stable_liquidity or not (surge_confirmed or standard_confirmed) or p["volume"] < prior["volume"] * 0.8:
                reject("ზრდა ან ლიკვიდობა არასტაბილურია")
                next_watch[pool]["streak"] = 1
                continue
            next_watch[pool]["streak"] = prior.get("streak", 1) + 1
            if next_watch[pool]["streak"] < ENTRY_CONFIRMATIONS:
                reject("დადასტურების მოლოდინი")
                continue
            if (p["mint"] in s["traded"] or risk.get(p["mint"], 0) > now or pool in positions
                    or any(pos["mint"] == p["mint"] for pos in positions.values())
                    or missing or pnl_today <= -DAILY_LOSS_LIMIT or len(positions) >= MAX_OPEN or s["cash"] < SIZE):
                reject("რისკის ან პოზიციის ლიმიტი")
                continue
            price = p["price"] * (1 + SLIPPAGE + SIZE / (p["liquidity"] / 2))
            qty = SIZE * (1 - FEE) / price
            positions[pool] = dict(name=p["name"], mint=p["mint"], qty=qty, cost=SIZE,
                                   opened=now, peak=1, partial=False, liquidity=p["liquidity"])
            s["traded"][p["mint"]] = now
            s["cash"] -= SIZE
            entries += 1
            reason = f"5m move {p['change']}%, volume ${p['volume']:.0f}, liquidity ${p['liquidity']:.0f}"
            if surge_confirmed:
                reason += " | სწრაფი ზრდის დადასტურება"
            db.execute("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (now, p["mint"], pool, p["name"], "BUY", reason, price, qty, SIZE, None))
        # Preserve missing observations for retry without treating them as fresh signals.
        for pool, previous in watch.items():
            if pool not in pools and len(next_watch) < MAX_WATCH and now - previous["ts"] < 300:
                next_watch[pool] = dict(previous, streak=0)
        s["risk"] = {mint: expiry for mint, expiry in risk.items() if expiry > now}
        s["watch"] = next_watch
        s["traded"] = {mint: stamp for mint, stamp in s["traded"].items() if now - stamp < 86400}
        if not missing:
            value = s["cash"] + sum(proceeds(pools[pool], pos["qty"])[1] for pool, pos in positions.items())
            s["equity"] = [now, value]
            s["peak"] = max(s["peak"], value)
            s["drawdown"] = max(s["drawdown"], 1 - value / s["peak"])
        db.execute("UPDATE state SET payload=? WHERE id=1", (json.dumps(s),))
    existing_count = sum(key in pools and market_group(pools[key], now) == "existing" for key in next_watch)
    signals = sum(w["ready"] or w["surge"] for k,w in next_watch.items() if k in pools)
    surges = sum(w["surge"] for k,w in next_watch.items() if k in pools)
    print(f"\nსკანირება: {len(discovered)} წყვილი | დაკვირვება: {len(next_watch)} | "
          f"არსებული Pump: {existing_count} | სიგნალები: {signals} | სწრაფი ზრდა: {surges} | "
          f"ყიდვა: {entries} | დახურვა: {exits}", flush=True)
    if diagnostics:
        print("ფილტრები: " + " | ".join(f"{k}: {v}" for k,v in diagnostics.items()), flush=True)
    for pool in missing:
        print(f"გასაყიდად მოქმედ კოტირებას ველოდებით: {positions[pool]['name']} ({pool})", flush=True)
