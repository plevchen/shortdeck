import unittest
from dataclasses import replace

from game.services import calculations as c
from game.services.storage import encode, decode_game, decode_receipt


class ConversionRateTests(unittest.TestCase):
    def test_default_legacy_and_custom_rate(self):
        g = c.Game()
        self.assertEqual(g.conversion_rate, 10)
        old = encode(g)
        old.pop('conversion_rate')
        self.assertEqual(decode_game(old), g)
        g = c.set_conversion_rate(g, 20)
        self.assertEqual(decode_game(encode(g)), g)
        for rate in (0, -1, 1.5, True):
            with self.assertRaises(c.GameError):
                c.set_conversion_rate(g, rate)
        for pid in ('A', 'B'):
            g = c.add_player(g, pid, pid)
        g = c.initiate_game(g)
        with self.assertRaises(c.GameError):
            c.set_conversion_rate(g, 10)
        g = c.start_hand(g)
        g, receipt = c.settle_hand(g, {'A': 1}, seed=1)
        self.assertEqual(c.undo_hand(g, decode_receipt(encode(receipt))).conversion_rate, 20)

    def test_final_transfers_default_and_custom(self):
        g = c.Game(players=(
            c.Player('A', 'A', 15000, 5000),
            c.Player('B', 'B', 0, 5000),
            c.Player('C', 'C', 0, 5000),
        ))
        net, payments = c.converted_settlement(g)
        self.assertEqual(net, {'A': 100000, 'B': -50000, 'C': -50000})
        self.assertEqual(payments['B'], (('A', 50000),))
        self.assertEqual(c.format_settlement_amount(net['A'], signed=True), '+1,000')
        self.assertEqual(c.format_settlement_amount(net['B'], signed=True), '-500')
        self.assertEqual(c.format_settlement_amount(payments['B'][0][1]), '500')
        net, _ = c.converted_settlement(replace(g, conversion_rate=20))
        self.assertEqual(net['A'], 50000)
        self.assertEqual(c.format_settlement_amount(net['A'], signed=True), '+500')
        net, payments = c.converted_settlement(replace(g, conversion_rate=3))
        self.assertEqual(sum(net.values()), 0)
        self.assertEqual(net['A'], sum(amount for _, amount in payments['B'] + payments['C']))
        self.assertEqual(c.format_settlement_amount(net['B']), '-1,666.67')
        self.assertEqual(g.players[0].net, 10000)
