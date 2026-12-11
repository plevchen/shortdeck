# PokerChips — local Django scorekeeper

A manual friendly-game scorekeeper for a laptop connected to a TV. Django 5.2, SQLite, HTMX 2, Tailwind CSS 4 Play CDN, SortableJS and Plotly. No Node.js, npm, frontend build or deployment required. Python 3.10+ (3.12 or 3.13 recommended).

## Install on macOS / Linux

Extract the ZIP and open Terminal in the `pokerchips_django` directory containing `manage.py`.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Open http://127.0.0.1:8000/ . On Windows activate with `.venv\Scripts\activate` instead. The first visit creates a session named for today's date. Settings lets you add players with optional opening buy-ins, or create a separate session. Refreshing/restarting the server does not reset your data; `db.sqlite3` holds all sessions. Back up that file when the server is stopped. The application is deliberately bound to localhost by default; use HDMI or display mirroring to put the browser on a TV, and browser full screen for viewing. It has no authentication and is not intended for internet exposure or a shared network.

## Optional demo

With the virtual environment activated, run:

```sh
python manage.py demo_game
```

Creates a separate example with five players and eight settled hands. It never overwrites existing sessions. Open the printed URL.

## Playing

1. Settings: add players and buy-ins (e.g. 20,000 each). The first buy-in is unrestricted; subsequent added amounts are capped by the largest other active player's stack rounded down to 5,000. Players can join, cash out/leave, or rejoin between hands. Drag handles or arrows reorder seats. Edit the ante in multiples of 100.
2. Home: Start hand automatically deducts the ante. Call shows the additional amount required, Check appears when nothing is due, Raise means total bet on the current street, Max uses the entire available stack, Fold excludes a player from winnings. Next street clears only street bets, not the pot.
3. In Settle hand, assign rank 1 to the winner and 2, 3, etc. where needed for side pots. Equal ranks split; lower-ranking players may be left blank if no contested pot requires their rank. The engine validates outstanding calls and all contributions before applying winnings. A sole eligible player wins automatically.
4. Open Action history to correct an earlier action or delete it. Later actions are replayed and invalid changes rejected. Undo last action and Cancel hand are available. Reopen hand restores the latest settled hand if no intervening state changes invalidate it. Earlier hands cannot be edited across later completed hands.
5. Final game is an explicit Start final game action rather than a persistent toggle. It is available on either tab when at least two active players have nonzero remainders modulo 5,000. Then go to Home and enter ranks. The engine awards the entire special pot to the best rank, or splits among tied winners. It does not close the session or force all balances to multiples of 5,000 if cash-outs/ties make that impossible.
6. Game progression defaults to net chips (like the sketch with positive and negative values), with a Chip balance option. Buy-ins are black markers. The chart records completed hands and join/buy-in/leave/rejoin events, not intermediate bets. Net results are based on settled balances while a hand is open. Leaving cashes out the player's stack, so the balance chart drops to zero while net results are preserved.

## Architecture

- `game/services/calculations.py`: original immutable engine, unchanged. No Django imports.
- `game/services/storage.py`: JSON encoding and decoding, history snapshots, chart data.
- `game/models.py`: one Session row per game day, with JSON game state, event history (including detailed hand receipts), last settlement and pending random seed. This avoids normalizing a small local data set prematurely. Every update uses an atomic revision-conditional SQL update, so stale/duplicate submissions cannot double-spend chips. CSRF protection is enabled.
- `game/views.py`: server validation, operation dispatch and context building. HTMX requests return only the workspace fragment. Regular requests render the page/redirect.
- `game/templates/game/`: two pages, shared workspace, inline outline SVG icons. Tailwind uses the official browser Play CDN script in `base.html`.
- `game/static/game/app.js`: Plotly, SortableJS, numeric formatting and Max controls. No chip calculations on the client.
- `game/tests/`: original engine tests, JSON adapter tests and Django integration tests.

## Tests

```sh
python manage.py check
python manage.py test -v 2
```

The standard-library engine and serialization tests can also run without Django:

```sh
python -m unittest game.tests.test_calculations game.tests.test_storage -v
```

35 engine and serialization tests passed during preparation; Python compile and JavaScript syntax checks also passed. Django integration tests are included but were not executed in the preparation environment because Django was unavailable and package downloads were blocked. Run them locally before relying on the scorekeeper. Browser rendering and CDN loading also need a local check.

## CDN / offline use

Tailwind, HTMX, Plotly and SortableJS are loaded from CDN script URLs in `base.html`. This means the app/database run locally but the browser needs internet to load those libraries (unless cached). For fully offline use, download those four JS assets to `game/static/game/vendor/` and replace their script URLs with Django `{% static %}` paths. The app intentionally uses development settings and Tailwind Play CDN, not production deployment infrastructure.

## Engine rules and limitations

See `ENGINE.md` for the full calculation rules. This is a manual scorekeeper, not a full poker referee. The operator is responsible for turn order, cards, official minimum raise rules, and when a street is complete. The engine enforces chip conservation, the 100-chip denomination, available stacks, buy-in limits, and side-pot eligibility. Odd-chip priority uses starting stacks; ties use a seed stored for repeatable correction. Players and buy-ins can change between hands, not while a hand is open. Saved sessions can be revisited and edited; there is no session lock or multi-user authentication. No real payment processing is implemented.
