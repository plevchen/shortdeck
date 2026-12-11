# PokerChips calculation engine

Standalone Python 3.10+; no Django, external dependencies, network or database.

## Run tests

From this directory:

```sh
python -m unittest -v
```

## Example

```python
from secrets import randbits
from calculations import (
    Game, Action, add_player, buy_in, start_hand, act,
    hand_view, settle_hand, standings, undo_hand,
)

game = Game()
for player_id, name in [('A', 'Alice'), ('B', 'Bob'), ('C', 'Carol')]:
    game = add_player(game, player_id, name)
    game = buy_in(game, player_id, 10_000)

game = start_hand(game)  # all three automatically pay the 100 ante

game = act(game, Action('raise_to', 'A', 1_000))
game = act(game, Action('call', 'B'))
game = act(game, Action('fold', 'C'))
print(hand_view(game).pot)  # 2300

# Bob wins. Alice need not be ranked because Bob is the best
# eligible player in every contested pot.
game, receipt = settle_hand(game, {'B': 1}, seed=randbits(64))
print(standings(game))  # Alice 8900, Bob 11200, Carol 9900

# Optional correction: reopen the just-completed hand.
game = undo_hand(game, receipt)
# Then edit_action / replace_actions, and settle again using receipt.seed.
```

## Public functions

| Function | Purpose |
|---|---|
| `add_player`, `rename_player`, `reorder_players` | Roster and seating order |
| `buy_in_limit`, `buy_in` | Enforce the table's buy-in limit |
| `leave_player`, `rejoin_player` | Cash out and retain historical results |
| `set_ante` | Set a positive multiple of 100 |
| `start_hand(game, final=False)` | Open a regular or special remainder hand |
| `hand_view` | Derive pot, contributions, available stacks and current street bets |
| `act` | Add a betting action |
| `edit_action`, `replace_actions` | Correct an action or replay a replacement action log |
| `cancel_hand` | Roll back the entire open hand |
| `allocate_pots` | Calculate side pots independently from a contribution mapping |
| `settle_hand` | Distribute all chips and return new state plus detailed receipt |
| `undo_hand` | Reopen the most recently settled hand if current state matches receipt |
| `standings` | Available chips, committed chips, cumulative buy-ins/cash-outs, net results |
| `check_balance` | Validate integer denomination and conservation |

All changes return new immutable `Game` objects. Assign the returned object to persist a change. Invalid input raises `GameError`, without changing the original state. The `HandView` dictionaries and the `standings` rows are fresh derived values and can be modified without affecting game state.

### Betting actions

`Action('fold', player_id)`, `Action('check', player_id)`, `Action('call', player_id)`, `Action('all_in', player_id)`, `Action('raise_to', player_id, amount)`, `Action('next_street')`.

A raise-to amount is the **total bet for the current betting street**, not the amount added and not the cumulative hand contribution. Ante is separate. `hand_view(game).to_call(id)` and `.max_raise_to(id)` can drive the UI. A short call automatically goes all-in. `next_street` resets street bets but retains total pot contributions. No street can advance while required calls are outstanding. Settlement may occur before the river because the operator is trusted to decide when betting has finished.

### Settlement assumptions

- All amounts are multiples of 100. Buy-ins are positive multiples of 5,000. The first buy-in is unrestricted; subsequent buy-ins (the added amount, not the resulting balance) are capped at the highest stack of another active player rounded down to 5,000. If no other active player has at least 5,000, a subsequent buy-in is unavailable. No house-imposed maximum or currency conversion is defined.
- Players join, leave, change seats and buy in between hands, including during an ongoing session. A departing player cashes out their full stack; their historical result remains. Players with zero chips do not enter a hand. A short stack posts up to its available balance as ante.
- Normal side pots are contribution layers, merged when adjacent layers have identical eligibility. Folded players contribute but cannot win. An unmatched one-contributor layer is refunded. Each contested pot uses the best eligible rank. Equal ranks split. Omitted ranks are lower than entered ones; if multiple players contest a pot and none is ranked, the engine asks for more information. A sole eligible player wins that pot automatically. An impossible pot with no eligible player is rejected.
- Odd 100-chip units go to the tied players with the lowest **start-of-hand stack** first. Equal starting stacks use a seeded random ordering. Each settlement requires an integer seed. Generate it once (`secrets.randbits(64)`) and store it; reuse it for corrections. No float math or rounding that creates chips.
- Final hand: every active player whose stack has a nonzero remainder modulo 5,000 contributes that remainder, without a separate ante. At least two must participate. No normal betting actions or side pots. Best rank wins the whole pot, or tied best ranks split it using the same odd-chip rule. Final-hand settlement does not automatically close the session. If the active total isn't a multiple of 5,000, or winners tie, some remaining balances may not be multiples of 5,000. No chips are created or deleted to force a multiple.
- This is a manual scorekeeper, not a full Texas Hold'em rules referee. It does not enforce turn order, dealer/blind rules, minimum raise increments, reopening of betting after a short raise, every player's check on a zero-bet street, or evaluate cards. The operator enters actions and winner ranks. It rejects overspending and unmatched outstanding calls. The rules can be extended later without changing the side-pot allocator.

## Django integration later

Store a session, player records, open-hand action log, completed-hand receipts and buy-in/cash-out events in SQLite. Apply the engine on the server, with transactional writes and a state/version check so repeated HTMX submissions cannot settle a hand twice. Save the settlement seed and actual awards; for plotting, save the completed-hand balance and net result for every player, and buy-in event markers at the relevant hand number. Use `standings` for the live display. `Game.players[].balance` is the settled starting stack while a hand is open; **never** use it as the live available balance. Use `hand_view` or `standings` instead.

This package does not yet implement database persistence, historical edits across later hands, Django views, HTMX, Tailwind or Plotly. Undo is provided for the latest completed hand only (when the current game equals its receipt's after-state), and restores its open action log. A complete historical revision would require replaying all later events with validation.
