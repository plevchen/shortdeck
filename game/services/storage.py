"""JSON adapter for the immutable calculation engine; never use pickle."""
from dataclasses import asdict
from .calculations import Game, Player, Hand, Action, Receipt, Settlement, Pot


def encode(value):
    return asdict(value)


def decode_game(data):
    if not data:
        return Game()
    hand = data['hand']
    return Game(tuple(Player(**p) for p in data['players']), data['ante'], data['hands_played'],
                None if hand is None else Hand(hand['final'], tuple(Action(**a) for a in hand['actions'])))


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
        # A cash-out is shown as the final stack dropping to zero in balance mode.
        traces.append({'name': p.name, 'id': p.id, 'active': p.active, 'color_index': first_seen.get(p.id, 0), 'points': points})
    return traces
