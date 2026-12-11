"""Sharpest Paper Sprint bot v5: snipe the crowd early and tiny, pyramid the runners.

Why this shape (from the dev window, Nov 2-3):
  * Most pump.fun coins peak within ~10 slots of creation and then bleed.
    Buying the first 5% wiggle buys the top. The money is in the first
    seconds, but only on coins a CROWD is buying: distinct buyer wallets in
    a coin's first 25 slots predict whether it ever reaches 2x (0 buyers:
    2%, 1-2: 7%, 3-5: 33%, 6-10: 38%, 11+: 74%). A single whale (or the
    dev) buying is a rug signal; a crowd is a run. So the entry is: young
    coin, at least ``min_buyers`` distinct buyers, real net buying, and
    real reserves above ``snipe_min_rq_sol``. The first buy is deliberately
    TINY (0.003 SOL): by the time a coin has 6 buyers and 1 SOL of reserves
    its price is already 1.48x create (median) and the peak after that entry
    is only 1.20x -- the crowd has already bought the move. A meaningful
    buy is impossible early (the 1%-of-reserves cap), so the first buy is a
    cheap reservation at a good price and size comes from pyramid adds.
  * The 1%-of-real-reserves size cap means the first buy can only be the
    0.01 SOL floor, so size comes from PYRAMIDING: add a bigger slice each
    time the price rises another 50% above the last entry, while buying is
    still flowing in. The few coins that run 3-10x are where the PnL lives.
  * Exits are WIDE on purpose: runners dip 50%+ from their running peak on
    the way up (median dip after 2x is 52%), so a tight trail shakes out
    every winner. The crowd filter (not the stop) is what keeps the losers
    few. Losers are cut at -30% from cost, winners sell half at +100% and
    trail the rest at -50% from peak, and nothing is held past ~600 slots
    unless it is already far up.

Everything is a pure function of the batches seen so far: fixed parameters,
no clock, no randomness, no network, sorted iteration (buyer sets are only
ever counted, never iterated). The same input gives the same replies byte
for byte.
"""

import json
import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402  (after the sys.path line: -P leaves the script dir off sys.path)

SOL = makefun_bot.LAMPORTS_PER_SOL

DEFAULT_PARAMS = {
    # snipe entry: young coin + real early buying flow from MANY wallets.
    # Distinct buyers is the strongest early signal in the dev window:
    #   0 buyers in first 25 slots -> 2% of coins reach 2x
    #   1-2 buyers -> 7% reach 2x
    #   3-5 buyers -> 33% reach 2x
    #   6-10 buyers -> 38% reach 2x
    #   11+ buyers -> 74% reach 2x
    # A single whale (or the dev) buying is a rug signal; a crowd is a run.
    "snipe_max_age": 25,         # max slots after creation to snipe
    "min_buyers": 8,              # distinct buyer wallets since creation
    "snipe_flow_sol": 0.1,        # net buy SOL since creation
    "snipe_flow_buys": 2,         # buy trades since creation
    "snipe_min_mult": 1.0,       # price must be up at least this much
    "snipe_min_rq_sol": 0.3,      # real reserves (cap >= 0.01 SOL)
    "first_sol": 0.003,           # tiny first buy (a counted trip needs
                                  # >= 0.01 SOL total, reached via adds)
    "min_buy_sol": 0.001,         # smallest single buy we will send
    # pyramid adds: each time price rises add_up above last entry price
    "add_up": 0.50,
    "add_sizes_sol": [0.10, 0.20, 0.40, 0.80],
    "max_stake_sol": 2.0,
    # counting add: once per position, when it is up count_add_up, add a
    # small slice so the round trip clears the 0.01 SOL guardrail floor.
    # The first buy is only 0.003 SOL, so without this only positions that
    # reach a full pyramid add count; in a quiet 6h window that can leave
    # fewer than the 20 counted coins the guardrail needs.
    "count_add_up": 0.30,
    "count_add_sol": 0.01,
    # exits: wide, because runners dip 50%+ from their peak on the way up.
    # A tight trail shakes out every winner; the crowd filter (not the stop)
    # is what keeps the losers few.
    "stop_loss": 0.20,            # sell all when value <= cost * (1 - stop)
    "tp1": 1.00, "tp1_frac": 0.50,        # sell half at +100%
    "trail_arm": 1.00, "trail_drop": 0.50,  # trail rest once +100% up
    "max_hold_slots": 600, "hold_if_up": 1.0,
    # limits
    "flow_window": 30,            # slots of recent-flow history (for adds)
    "max_entries_per_coin": 2,
    "max_positions": 5,
    "max_exposure_sol": 8.0,
    "max_slippage_bps": 10000,
}

PARAMS = dict(DEFAULT_PARAMS)
_env = os.environ.get("PUMP_PARAMS")
if _env:
    PARAMS.update(json.loads(_env))


class Tape:
    """Per-mint memory: create price, flow since creation, position state."""

    __slots__ = ("created_slot", "first_price", "flow", "flow_net", "flow_buys",
                 "since_net", "since_buys", "buyers", "entries", "adds",
                 "last_entry_price", "opened_slot", "peak_value", "tp_done",
                 "count_add_done")

    def __init__(self, created_slot, first_price):
        self.created_slot = created_slot
        self.first_price = first_price
        self.flow = deque()          # (slot, net_lamports, buys) for flow_window
        self.flow_net = 0
        self.flow_buys = 0
        self.since_net = 0           # net lamports since creation
        self.since_buys = 0
        self.buyers = set()          # distinct buyer wallets since creation
        self.entries = 0
        self.adds = 0
        self.last_entry_price = 0.0
        self.opened_slot = -1
        self.peak_value = 0
        self.tp_done = False
        self.count_add_done = False

    def prune(self, now, window):
        while self.flow and self.flow[0][0] <= now - window:
            _, net, buys = self.flow.popleft()
            self.flow_net -= net
            self.flow_buys -= buys

    def add_trade(self, slot, net_lamports, is_buy, user=None):
        self.flow.append((slot, net_lamports, 1 if is_buy else 0))
        self.flow_net += net_lamports
        self.flow_buys += 1 if is_buy else 0
        self.since_net += net_lamports
        self.since_buys += 1 if is_buy else 0
        if is_buy and user:
            self.buyers.add(user)


TAPES = {}          # mint -> Tape, first-seen order


def _price(curve):
    if curve.virtual_token_reserves <= 0:
        return 0.0
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def _value(tokens, curve):
    if curve.virtual_token_reserves <= 0:
        return 0
    return tokens * curve.virtual_quote_reserves // curve.virtual_token_reserves


def on_batch(state, batch):
    p = PARAMS
    now = state.slot
    tx = state.tx_fee_lamports()
    orders = []
    planned_cash = state.free_cash_lamports()
    planned_positions = state.committed_position_count()
    pending_buy = set()
    pending_sell = set()
    for po in state.pending.values():
        if po.order["side"] == "buy":
            pending_buy.add(po.order["mint"])
        else:
            pending_sell.add(po.order["mint"])

    # --- 1. fold this batch's events into the tapes ---------------------
    touched = []   # mints with a trade in this batch, in event order
    for e in batch["events"]:
        mint = e["mint"]
        kind = e["event"]
        if kind == "CreateEvent":
            if mint not in TAPES:
                price = (int(e["virtual_quote_reserves"])
                         / int(e["virtual_token_reserves"]))
                TAPES[mint] = Tape(e["slot"], price)
        elif kind == "TradeEvent":
            tape = TAPES.get(mint)
            if tape is None:
                continue
            q = int(e["sol_amount"])
            is_buy = bool(e["is_buy"])
            tape.add_trade(e["slot"], q if is_buy else -q, is_buy, e.get("user"))
            if mint not in touched:
                touched.append(mint)

    def buy(mint, lamports):
        nonlocal planned_cash
        if len(orders) >= 16:
            return False
        lamports = min(lamports, state.max_buy_lamports(mint))
        if lamports < int(p["min_buy_sol"] * SOL):
            return False
        if planned_cash < lamports + tx:
            return False
        orders.append({"side": "buy", "mint": mint, "quote_lamports": lamports,
                       "max_slippage_bps": p["max_slippage_bps"]})
        planned_cash -= lamports + tx
        return True

    def sell(mint, tokens):
        if len(orders) >= 16 or tokens <= 0:
            return False
        orders.append({"side": "sell", "mint": mint, "token_amount": tokens,
                       "max_slippage_bps": p["max_slippage_bps"]})
        return True

    # --- 2. exits and pyramid adds on held positions --------------------
    for mint in sorted(state.positions):
        if mint in pending_sell:
            continue
        holding = state.positions[mint]
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        tape = TAPES.get(mint)
        if tape is None:
            continue
        value = _value(holding.token_amount, curve)
        cost = holding.cost_lamports
        if cost <= 0:
            continue
        if tape.opened_slot < 0:
            tape.opened_slot = now
            tape.peak_value = value
        if value > tape.peak_value:
            tape.peak_value = value
        # hard stop
        if value <= int(cost * (1.0 - p["stop_loss"])):
            if sell(mint, holding.token_amount):
                continue
        # take profit: sell half at +tp1, then trail the rest
        if (not tape.tp_done) and value >= int(cost * (1.0 + p["tp1"])):
            sell_tokens = int(holding.token_amount * p["tp1_frac"])
            if sell(mint, sell_tokens):
                tape.tp_done = True
                tape.peak_value = _value(holding.token_amount - sell_tokens, curve)
                continue
        # trailing exit once armed
        if (tape.peak_value >= int(cost * (1.0 + p["trail_arm"]))
                and value <= int(tape.peak_value * (1.0 - p["trail_drop"]))):
            if sell(mint, holding.token_amount):
                continue
        # time stop unless already far up
        if (now - tape.opened_slot > p["max_hold_slots"]
                and value < int(cost * (1.0 + p["hold_if_up"]))):
            if sell(mint, holding.token_amount):
                continue
        # --- counting add: small top-up so the trip clears 0.01 SOL ---
        if mint not in pending_buy and not tape.count_add_done:
            _price_now = _price(curve)
            if (tape.last_entry_price > 0
                    and _price_now >= tape.last_entry_price * (1.0 + p["count_add_up"])):
                tape.prune(now, p["flow_window"])
                if tape.flow_net > 0:
                    _stake = cost + sum(int(po.order["quote_lamports"])
                                        for po in state.pending.values()
                                        if po.order["side"] == "buy"
                                        and po.order["mint"] == mint)
                    if _stake < int(p["max_stake_sol"] * SOL):
                        if buy(mint, int(p["count_add_sol"] * SOL)):
                            tape.count_add_done = True
        # --- pyramid add: price up another add_up since last entry -----
        if mint in pending_buy:
            continue
        if tape.adds >= len(p["add_sizes_sol"]):
            continue
        price = _price(curve)
        if tape.last_entry_price <= 0:
            tape.last_entry_price = price
        if price < tape.last_entry_price * (1.0 + p["add_up"]):
            continue
        tape.prune(now, p["flow_window"])
        if tape.flow_net <= 0:
            continue
        stake = cost + sum(int(po.order["quote_lamports"])
                           for po in state.pending.values()
                           if po.order["side"] == "buy"
                           and po.order["mint"] == mint)
        if stake >= int(p["max_stake_sol"] * SOL):
            continue
        want = min(int(p["add_sizes_sol"][tape.adds] * SOL),
                   int(p["max_stake_sol"] * SOL) - stake)
        if buy(mint, want):
            tape.adds += 1
            tape.last_entry_price = price

    # --- 3. snipe entries on young coins that traded this batch ---------
    exposure_cap = int(p["max_exposure_sol"] * SOL)
    for mint in touched:
        if len(orders) >= 16:
            break
        if mint in state.positions or mint in pending_buy:
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        tape = TAPES.get(mint)
        if tape is None:
            continue
        if tape.entries >= p["max_entries_per_coin"]:
            continue
        age = now - tape.created_slot
        if age > p["snipe_max_age"]:
            continue
        price = _price(curve)
        if price <= 0 or tape.first_price <= 0:
            continue
        if price < tape.first_price * p["snipe_min_mult"]:
            continue
        if tape.since_net < int(p["snipe_flow_sol"] * SOL):
            continue
        if tape.since_buys < p["snipe_flow_buys"]:
            continue
        if len(tape.buyers) < p["min_buyers"]:
            continue
        if curve.real_quote_reserves < int(p["snipe_min_rq_sol"] * SOL):
            continue
        if planned_positions >= p["max_positions"]:
            continue
        committed = sum(h.cost_lamports for h in state.positions.values())
        committed += sum(int(po.order["quote_lamports"])
                         for po in state.pending.values()
                         if po.order["side"] == "buy")
        committed += sum(o["quote_lamports"] for o in orders if o["side"] == "buy")
        if committed >= exposure_cap:
            continue
        if buy(mint, int(p["first_sol"] * SOL)):
            tape.entries += 1
            tape.adds = 0
            tape.last_entry_price = price
            tape.opened_slot = now
            tape.peak_value = 0
            tape.tp_done = False
            tape.count_add_done = False
            planned_positions += 1

    return orders


def main():
    makefun_bot.run(on_batch)


if __name__ == "__main__":
    main()
