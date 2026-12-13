import csv
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from game.services import calculations as c
from game.services.storage import encode, snapshot, hand_ledger
from game.services.history_csv import ledger_csv, save_history_csv, delete_history_csv


class HistoryCSVTests(unittest.TestCase):
    def sample(self):
        game = c.Game()
        history = []
        for pid, name in [('a', 'ABC'), ('b', 'B')]:
            game = c.add_player(game, pid, name)
            history.append(snapshot(game, 'join', pid))
        game = c.initiate_game(game)
        history.append(snapshot(game, 'initiate', amount=game.buy_in_unit))
        game = c.start_hand(game)
        game = c.act(game, c.Action('all_in', 'a'))
        game = c.act(game, c.Action('call', 'b'))
        game, receipt = c.settle_hand(game, {'b': 1}, seed=1)
        history.append(snapshot(game, 'hand', receipt=receipt))
        game = c.buy_in(game, 'a', 5000)
        history.append(snapshot(game, 'buy_in', 'a', 5000))
        game = c.start_hand(game)
        game = c.act(game, c.Action('fold', 'a'))
        game, receipt = c.settle_hand(game, {}, seed=2)
        history.append(snapshot(game, 'hand', receipt=receipt))
        return game, history

    def test_rows_and_buyins(self):
        game, history = self.sample()
        rows = list(csv.reader(io.StringIO(ledger_csv(hand_ledger(history, game)).decode('utf-8-sig'))))
        self.assertEqual(rows[:7], [
            ['Hand 1', 'ABC', 'B'], ['Initial', '5000', '5000'],
            ['Bets', '5000', '5000'], ['Actions', 'Lost', 'Won'],
            ['Result', '0', '10000'], ['Buy-ins after', '5000', '0'], ['', '', ''],
        ])
        self.assertEqual(rows[7], ['Hand 2', 'ABC', 'B'])
        self.assertEqual(rows[8], ['Initial', '5000', '10000'])
        self.assertEqual(rows[10], ['Actions', 'Folded', 'Won'])

    def test_multiple_winner_labels(self):
        game = c.Game()
        for pid in ('a', 'b', 'c'):
            game = c.add_player(game, pid, pid)
        game = c.start_hand(c.initiate_game(game))
        game, receipt = c.settle_hand(game, {'a': 1, 'b': 1}, seed=1)
        history = [snapshot(game, 'hand', receipt=receipt)]
        rows = list(csv.reader(io.StringIO(ledger_csv(hand_ledger(history, game)).decode('utf-8-sig'))))
        self.assertEqual(rows[3], ['Actions', 'Won 1', 'Won 1', 'Lost'])

    def test_replace_and_renumber(self):
        game, history = self.sample()
        session = SimpleNamespace(pk=6, history=history, state=encode(game))
        with tempfile.TemporaryDirectory() as root:
            path, content = save_history_csv(root, session, 'Dec 12, 2026')
            self.assertEqual(path.read_bytes(), content)
            session.state = encode(c.rename_player(game, 'a', 'New name'))
            new_path, content = save_history_csv(root, session, 'Dec 12, 2026 #1')
            self.assertFalse(path.exists())
            self.assertIn(b'New name', content)
            other = new_path.parent / 'manual.csv'
            other.write_text('keep')
            delete_history_csv(root, 6)
            self.assertFalse(new_path.exists())
            self.assertTrue(other.exists())

    def test_formula_names_and_missing_values(self):
        ledger = {'columns': [{'name': '=2+2'}], 'hands': [{'number': 1, 'final': True,
            'cells': [{'initial': None, 'bet': None, 'status': '—', 'result': 0, 'buyin': 0}]}]}
        rows = list(csv.reader(io.StringIO(ledger_csv(ledger).decode('utf-8-sig'))))
        self.assertEqual(rows[0], ['Hand 1 — Final game', "'=2+2"])
        self.assertEqual(rows[1], ['Initial', ''])
        self.assertEqual(rows[4], ['Result', '0'])
