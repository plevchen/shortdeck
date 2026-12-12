import json
import unittest
from game.services import calculations as c
from game.services.storage import encode, decode_game, decode_receipt, chart_data, snapshot, hand_ledger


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


    def test_ledger_side_pots_buyins_late_join_and_cashout(self):
        g = c.Game()
        for pid in 'ABCDE':
            g = c.add_player(g, pid, pid)
        g = c.initiate_game(g)
        history = [snapshot(g, 'initiate', amount=5000)]
        g = c.start_hand(g)
        for kind, pid, value in [('fold','A',None), ('raise_to','B',900),
                                 ('call','C',None), ('call','D',None), ('fold','E',None)]:
            g = c.act(g, c.Action(kind,pid,value))
        g, receipt = c.settle_hand(g, {'B':1}, seed=1)
        history.append(snapshot(g, 'hand', receipt=receipt))
        g = c.start_hand(g)
        for kind, pid in [('fold','D'),('fold','E'),('all_in','C'),('all_in','A'),('call','B')]:
            g = c.act(g, c.Action(kind,pid))
        g, receipt = c.settle_hand(g, {'C':1,'B':2}, seed=2)
        history.append(snapshot(g, 'hand', receipt=receipt))
        g = c.buy_in(g,'A',5000)
        history.append(snapshot(g,'buy_in','A',5000))
        g = c.add_player(g,'F','Frank')
        history.append(snapshot(g,'join','F'))
        g = c.buy_in(g,'F',5000)
        history.append(snapshot(g,'buy_in','F',5000))
        g = c.leave_player(g,'D')
        history.append(snapshot(g,'leave','D'))
        g = c.reorder_players(g, 'FEDCBA')
        ledger = hand_ledger(history,g)
        self.assertEqual([p['id'] for p in ledger['columns']], list('ABCDEF'))
        first, second = ledger['hands']
        self.assertEqual([p['initial'] for p in first['cells']], [5000]*5+[None])
        self.assertEqual([p['bet'] for p in first['cells']], [100,1000,1000,1000,100,None])
        self.assertEqual([p['result'] for p in first['cells']], [4900,7200,4000,4000,4900,None])
        self.assertEqual([p['status'] for p in first['cells']], ['Folded','Won 1','Lost','Lost','Folded','—'])
        self.assertEqual([p['result'] for p in second['cells']], [0,4100,12200,3900,4800,None])
        self.assertEqual([p['status'] for p in second['cells']], ['Lost','Won 2','Won 1','Folded','Folded','—'])
        self.assertEqual([p['buyin'] for p in second['cells']], [5000,0,0,0,0,5000])
        self.assertTrue(second['has_cashouts'])
        self.assertEqual(second['cells'][3]['cashout'],3900)
        for hand in ledger['hands']:
            for cell in hand['cells']:
                if cell['bet'] is not None:
                    self.assertEqual(cell['initial'] - cell['bet'] + cell['won'] + cell['refund'],cell['result'])

    def test_ledger_final_hand_and_automatic_winner(self):
        g = c.initiate_game(c.add_player(c.add_player(c.Game(),'A','A'),'B','B'))
        g = c.act(c.start_hand(g),c.Action('fold','A'))
        g, first = c.settle_hand(g,{},seed=0)
        g, final = c.settle_hand(c.start_hand(g,final=True),{'A':1},seed=0)
        ledger = hand_ledger([snapshot(first.after,'hand',receipt=first),
                              snapshot(final.after,'hand',receipt=final)],g)
        self.assertEqual(ledger['hands'][0]['cells'][1]['status'],'Won')
        self.assertTrue(ledger['hands'][1]['final'])
        self.assertEqual(sum(p['result'] for p in ledger['hands'][1]['cells']),10000)

    def test_ledger_missing_receipt_not_invented(self):
        self.assertEqual(hand_ledger([{'kind':'hand','hand':1,'players':{}}],c.Game())['hands'],
                         [{'number':1,'unavailable':True}])


class BuyInEditTests(unittest.TestCase):
    def setup_interval(self):
        g = c.Game(tuple(c.Player(pid, pid, stack, 5000)
                         for pid, stack in [('A', 15000), ('B', 0), ('C', 0)]))
        history = [snapshot(g, 'initiate', amount=5000)]
        g = c.buy_in(g, 'B', 15000)
        history.append(snapshot(g, 'buy_in', 'B', 15000))
        return g, history

    def test_correct_purchase_and_chart_without_duplicate(self):
        from game.services.storage import editable_buyins, edit_buyin
        g, history = self.setup_interval()
        g = c.buy_in(g, 'C', 10000)
        history.append(snapshot(g, 'buy_in', 'C', 10000))
        self.assertEqual(set(editable_buyins(history, g)), {'B', 'C'})
        corrected, events = edit_buyin(history, g, 'B', 5000)
        self.assertEqual(corrected.players[1].balance, 5000)
        self.assertEqual(corrected.players[1].bought_in, 10000)
        self.assertEqual(corrected.players[1].net, g.players[1].net)
        self.assertEqual(events[1]['amount'], 5000)
        self.assertEqual(events[2]['players']['B']['balance'], 5000)
        self.assertEqual(history[1]['amount'], 15000)
        self.assertEqual(len(events), len(history))
        points = chart_data(events, corrected)[1]['points']
        self.assertEqual([p['amount'] for p in points if p['buyin']], [5000, 5000])
        c.check_balance(corrected)

    def test_reject_invalid_amount_or_active_hand(self):
        from game.services.storage import editable_buyins, edit_buyin
        g, history = self.setup_interval()
        for invalid in (0, 6000, 20000):
            with self.assertRaises(c.GameError):
                edit_buyin(history, g, 'B', invalid)
        opened = c.start_hand(g)
        self.assertEqual(editable_buyins(history, opened), {})
        with self.assertRaises(c.GameError):
            edit_buyin(history, opened, 'B', 5000)
        opened = c.act(opened, c.Action('fold', 'B'))
        settled, receipt = c.settle_hand(opened, {}, seed=1)
        history.append(snapshot(settled, 'hand', receipt=receipt))
        self.assertEqual(editable_buyins(history, settled), {})

    def test_reject_correction_invalidating_later_purchase(self):
        from game.services.storage import edit_buyin
        g, history = self.setup_interval()
        g = c.leave_player(g, 'A')
        history.append(snapshot(g, 'leave', 'A'))
        g = c.buy_in(g, 'C', 15000)
        history.append(snapshot(g, 'buy_in', 'C', 15000))
        with self.assertRaisesRegex(c.GameError, 'later buy-in'):
            edit_buyin(history, g, 'B', 5000)
        corrected, events = edit_buyin(history, g, 'C', 5000)
        corrected, events = edit_buyin(events, corrected, 'B', 5000)
        c.check_balance(corrected)

    def test_ledger_updates_original_buyin(self):
        from game.services.storage import edit_buyin
        g = c.initiate_game(c.add_player(c.add_player(c.Game(), 'A', 'A'), 'B', 'B'))
        history = [snapshot(g, 'initiate', amount=5000)]
        g = c.start_hand(g)
        g = c.act(g, c.Action('all_in', 'A'))
        g = c.act(g, c.Action('call', 'B'))
        g, receipt = c.settle_hand(g, {'B': 1}, seed=1)
        history.append(snapshot(g, 'hand', receipt=receipt))
        g = c.buy_in(g, 'A', 10000)
        history.append(snapshot(g, 'buy_in', 'A', 10000))
        g, history = edit_buyin(history, g, 'A', 5000)
        hand = hand_ledger(history, g)['hands'][0]
        self.assertEqual(hand['cells'][0]['result'], 0)
        self.assertEqual(hand['cells'][0]['buyin'], 5000)
        self.assertEqual(decode_receipt(history[1]['receipt']), receipt)
