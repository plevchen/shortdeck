import json
import unittest
from game.services import calculations as c
from game.services.storage import encode, decode_game, decode_receipt, chart_data, snapshot


class StorageTests(unittest.TestCase):
    def test_game_and_receipt_roundtrip(self):
        g=c.Game()
        for p in ('A','B','C'):
            g=c.buy_in(c.add_player(g,p,p),p,10000)
        g=c.start_hand(g)
        g=c.act(g,c.Action('raise_to','A',1000))
        g=c.act(g,c.Action('call','B'))
        g=c.act(g,c.Action('fold','C'))
        self.assertEqual(decode_game(json.loads(json.dumps(encode(g)))),g)
        after,r=c.settle_hand(g,{'B':1},seed=2**63+1)
        restored=decode_receipt(json.loads(json.dumps(encode(r))))
        self.assertEqual(restored,r)
        self.assertEqual(c.undo_hand(after,restored),g)

    def test_chart_events(self):
        g=c.add_player(c.Game(),'A','Alice')
        history=[snapshot(g,'join','A')]
        g=c.buy_in(g,'A',10000)
        history.append(snapshot(g,'buy_in','A',10000))
        points=chart_data(history,g)[0]['points']
        self.assertEqual([p['net'] for p in points],[0,0])
        self.assertEqual([p['balance'] for p in points],[0,10000])
        self.assertTrue(points[-1]['buyin'])

    def test_initial_buyin_markers(self):
        g=c.add_player(c.add_player(c.Game(),'A','Alice'),'B','Bob')
        g=c.initiate_game(g)
        history=[snapshot(g,'initiate',amount=c.BUY_IN_UNIT)]
        for trace in chart_data(history,g):
            self.assertEqual(trace['points'][0]['x'],0)
            self.assertEqual(trace['points'][0]['balance'],5000)
            self.assertEqual(trace['points'][0]['net'],0)
            self.assertTrue(trace['points'][0]['buyin'])
            self.assertEqual(trace['points'][0]['amount'],5000)
