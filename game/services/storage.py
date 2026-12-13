"""JSON adapter for the immutable calculation engine; never use pickle."""
from dataclasses import asdict
from .calculations import Game, Player, Hand, Action, Receipt, Settlement, Pot, BUY_IN_UNIT, DEFAULT_CONVERSION_RATE


def encode(value):
    return asdict(value)


def decode_game(data):
    if not data:
        return Game()
    hand = data['hand']
    return Game(tuple(Player(**p) for p in data['players']), data['ante'], data['hands_played'],
                None if hand is None else Hand(hand['final'], tuple(Action(**a) for a in hand['actions']),
                                               hand.get('include_departed', False)),
                data.get('buy_in_unit', BUY_IN_UNIT),
                data.get('conversion_rate', DEFAULT_CONVERSION_RATE))


def decode_receipt(data):
    s = data['settlement']
    pots = tuple(Pot(p['amount'], tuple(p['contributors']), tuple(p['eligible']),
                     tuple(tuple(a) for a in p['awards']), p['kind']) for p in s['pots'])
    return Receipt(decode_game(data['before']), decode_game(data['after']),
                   tuple(tuple(r) for r in data['ranks']), data['seed'],
                   Settlement(pots, tuple(tuple(a) for a in s['winnings']),
                              tuple(tuple(a) for a in s['refunds'])))


def snapshot(game, kind, player=None, amount=None, receipt=None):
    event = {'hand': game.hands_played, 'kind': kind, 'player': player, 'amount': amount,
             'players': {p.id: {'balance': p.balance, 'net': p.net, 'active': p.active} for p in game.players}}
    if receipt is not None:
        event['receipt'] = encode(receipt)
    return event


def chart_data(history, game):
    traces = []
    first_seen = {}
    for e in history:
        for pid in e['players']:
            if pid not in first_seen:
                first_seen[pid] = len(first_seen)
    for p in game.players:
        events = [e for e in history if p.id in e['players']]
        points = [{'x': e['hand'], 'balance': e['players'][p.id]['balance'],
                   'net': e['players'][p.id]['net'], 'label': e['kind'],
                   'buyin': (e['kind'] == 'buy_in' and e['player'] == p.id)
                             or (e['kind'] == 'initiate' and e['players'][p.id]['active']),
                   'amount': e['amount']} for e in events]
        traces.append({'name': p.name, 'id': p.id, 'active': p.active, 'color_index': first_seen.get(p.id, 0), 'points': points})
    return traces


def hand_ledger(history, game):
    """Read-only projection of settled receipts and subsequent funding events.

    Columns follow first appearance, not current seating. None means absent
    or not participating; zero is a recorded numeric value.
    """
    from .calculations import hand_view, retained_stack

    names = {p.id: p.name for p in game.players}
    order = dict.fromkeys(pid for event in history for pid in event['players'])
    order.update(dict.fromkeys(names))
    columns = [{'id': pid, 'name': names.get(pid, pid)} for pid in order]
    buyins = {}
    for event in history:
        number = event['hand']
        pid = event.get('player')
        if event['kind'] == 'buy_in' and number > 0:
            key = (number, pid)
            buyins[key] = buyins.get(key, 0) + event['amount']

    hands = []
    for event in history:
        if event['kind'] != 'hand':
            continue
        number = event['hand']
        if not event.get('receipt'):
            hands.append({'number': number, 'unavailable': True})
            continue
        receipt = decode_receipt(event['receipt'])
        view = hand_view(receipt.before)
        before = {p.id: retained_stack(p) for p in receipt.before.players}
        after = {p.id: retained_stack(p) for p in receipt.after.players}
        ranks = dict(receipt.ranks)
        winnings = dict(receipt.settlement.winnings)
        winner_count = sum(amount > 0 for amount in winnings.values())
        unranked_winner_rank = max(ranks.values(), default=0) + 1
        refunds = dict(receipt.settlement.refunds)
        cells = []
        for pid in order:
            bet = view.contributions.get(pid)
            won = winnings.get(pid, 0)
            if bet is None:
                status = '—'
            elif pid in view.folded:
                status = 'Folded'
            elif won > 0:
                status = (
                    'Won' if winner_count == 1
                    else f'Won {ranks.get(pid, unranked_winner_rank)}'
                )
            else:
                status = 'Lost'
            # A buy-in by a player who joined after this hand still belongs here.
            bought = buyins.get((number, pid), 0)
            cells.append({
                'initial': before.get(pid), 'bet': bet, 'status': status,
                'won': won, 'refund': refunds.get(pid, 0),
                'result': after.get(pid),
                'buyin': bought if pid in after or bought else None,
            })
        hands.append({'number': number, 'final': receipt.before.hand.final,
                      'cells': cells})
    return {'columns': columns, 'hands': hands}


def editable_buyins(history, game):
    """Return current-interval purchases that can still be corrected."""
    if game.hand is not None:
        return {}
    players = {p.id: p for p in game.players}
    edits = {}
    for index, event in enumerate(history):
        if event['hand'] != game.hands_played:
            continue
        pid = event.get('player')
        if event['kind'] in ('leave', 'rejoin', 'join'):
            edits.pop(pid, None)
        elif event['kind'] == 'buy_in' and index > 0:
            previous = history[index - 1]['players']
            player = players.get(pid)
            old = event['amount']
            if (not player or not player.active or player.balance != old
                    or pid not in previous or previous[pid]['balance'] != 0
                    or not previous[pid]['active']):
                continue
            maximum = max((v['balance'] for q, v in previous.items()
                           if q != pid and v['active']), default=0)
            limit = maximum // game.buy_in_unit * game.buy_in_unit
            if old > 0 and old <= limit:
                edits[pid] = {'index': index, 'amount': old, 'limit': limit}
    return edits


def edit_buyin(history, game, pid, chips):
    """Replace a purchase and propagate its balance delta through snapshots.

    Never change a completed hand receipt or another player's purchase.
    """
    from copy import deepcopy
    from dataclasses import replace
    from . import calculations as c

    c.require(game.hand is None, 'Finish or cancel the open hand first.')
    edit = editable_buyins(history, game).get(pid)
    c.require(edit is not None, 'This buy-in can no longer be edited.')
    c.amount(chips, game.buy_in_unit, positive=True)
    c.require(chips <= edit['limit'], f"Maximum buy-in is {edit['limit']:,} chips.")
    delta = chips - edit['amount']
    updated = deepcopy(history)
    index = edit['index']
    updated[index]['amount'] = chips
    for i in range(index, len(updated)):
        event = updated[i]
        c.require(event['hand'] == game.hands_played and event['kind'] != 'hand',
                  'Cannot edit a buy-in after another hand has been recorded.')
        if i > index and event['kind'] == 'buy_in':
            other = event['player']
            previous = updated[i - 1]['players']
            maximum = max((v['balance'] for q, v in previous.items()
                           if q != other and v['active']), default=0)
            limit = maximum // game.buy_in_unit * game.buy_in_unit
            c.require(event['amount'] <= limit,
                      'This correction would exceed the limit of a later buy-in. Edit that buy-in first.')
        c.require(pid in event['players'] and event['players'][pid]['active'],
                  'Cannot edit a buy-in after leaving the table.')
        event['players'][pid]['balance'] += delta
        # Net stays unchanged: balance and total bought in change equally.
    result = replace(game, players=tuple(
        replace(player, balance=player.balance + delta,
                bought_in=player.bought_in + delta) if player.id == pid else player
        for player in game.players))
    c.check_balance(result)
    return result, updated
