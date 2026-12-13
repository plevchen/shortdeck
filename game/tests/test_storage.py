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

    def test_departed_final_ledger_and_legacy_receipt(self):
        from dataclasses import replace
        g = c.Game(players=(c.Player('A','A',6500,5000),
                            c.Player('B','B',3500,5000)))
        g = c.leave_player(g,'B')
        opened = c.start_hand(g,final=True)
        after, receipt = c.settle_hand(opened,{'B':1},seed=1)
        restored = decode_receipt(json.loads(json.dumps(encode(receipt))))
        self.assertEqual(restored,receipt)
        ledger = hand_ledger([snapshot(after,'hand',receipt=receipt)],after)
        cell = ledger['hands'][0]['cells'][1]
        self.assertEqual((cell['initial'],cell['bet'],cell['result'],cell['status']),
                         (3500,3500,5000,'Won'))
        # Old receipts must not reinterpret the participants retroactively.
        old = c.Game(players=(c.Player('A','A',6500,5000),
                              c.Player('B','B',6000,5000),
                              c.Player('C','C',0,5000,2500,False)))
        old = replace(old,hand=c.Hand(final=True))
        old_after, old_receipt = c.settle_hand(old,{'A':1},seed=2)
        data = encode(old_receipt)
        del data['before']['hand']['include_departed']
        decoded = decode_receipt(data)
        self.assertEqual(c.hand_view(decoded.before).contributions,{'A':1500,'B':1000})
        self.assertEqual(decoded,old_receipt)
        self.assertEqual(c.undo_hand(old_after,decoded),old)

    def test_retained_stack_ledger_rejoin_and_final(self):
        # F leaves with 12,000; subsequent hands must not deduct antes.
        g = c.Game(players=(c.Player('A','A',6500,10000),
                            c.Player('B','B',6500,10000),
                            c.Player('F','F',12000,5000)))
        g = c.leave_player(g, 'F')
        self.assertEqual(g.players[2].balance, 12000)
        self.assertEqual(g.players[2].net, 7000)
        history = [snapshot(g, 'leave', 'F')]
        for winner in ('A','B'):
            opened = c.start_hand(g)
            self.assertNotIn('F', c.hand_view(opened).contributions)
            self.assertEqual(c.standings(opened)[2]['balance'], 12000)
            g, receipt = c.settle_hand(opened, {winner: 1}, seed=1)
            history.append(snapshot(g, 'hand', receipt=receipt))
        rejoined = c.rejoin_player(g, 'F')
        self.assertEqual(rejoined.players[2].balance, 12000)
        self.assertEqual(rejoined.players[2].bought_in, 5000)
        self.assertEqual(c.hand_view(c.start_hand(rejoined)).contributions['F'],100)
        final = c.start_hand(g, final=True)
        self.assertEqual(c.hand_view(final).contributions['F'], 2000)
        self.assertEqual(c.standings(final)[2]['balance'], 10000)
        self.assertEqual(c.cancel_hand(final), g)
        after, receipt = c.settle_hand(final, {'A':1}, seed=1)
        history.append(snapshot(after, 'hand', receipt=receipt))
        self.assertEqual(after.players[2].balance, 10000)
        self.assertEqual(after.players[2].net, 5000)
        self.assertEqual(sum(p.net for p in after.players), 0)
        self.assertEqual(c.undo_hand(after, receipt), final)
        self.assertEqual(decode_game(json.loads(json.dumps(encode(after)))), after)
        ledger = hand_ledger(history, after)
        self.assertEqual([(h['cells'][2]['initial'], h['cells'][2]['bet'],
                           h['cells'][2]['result']) for h in ledger['hands']],
                         [(12000,None,12000), (12000,None,12000), (12000,2000,10000)])
        self.assertEqual([p['balance'] for p in chart_data(history, after)[2]['points']],
                         [12000,12000,12000,10000])

    def test_legacy_departed_stack_display_and_rejoin(self):
        g = c.Game(players=(c.Player('A','A',6500,10000),
                            c.Player('B','B',6500,10000),
                            c.Player('F','F',0,5000,12000,False)))
        c.check_balance(g)
        self.assertEqual(c.standings(g)[2]['balance'], 12000)
        rejoined = c.rejoin_player(g, 'F')
        self.assertEqual((rejoined.players[2].balance, rejoined.players[2].cashed_out), (12000,0))
        self.assertEqual(rejoined.players[2].net, g.players[2].net)
        opened = c.start_hand(g)
        g, receipt = c.settle_hand(opened, {'A':1}, seed=1)
        history = [snapshot(g,'hand',receipt=receipt)]
        final = c.start_hand(g,final=True)
        self.assertEqual(c.standings(final)[2]['balance'],10000)
        after, receipt = c.settle_hand(final, {'A':1}, seed=1)
        history.append(snapshot(after,'hand',receipt=receipt))
        ledger = hand_ledger(history,after)
        self.assertEqual([(h['cells'][2]['initial'], h['cells'][2]['bet'],
                           h['cells'][2]['result']) for h in ledger['hands']],
                         [(12000,None,12000),(12000,2000,10000)])
        self.assertEqual(c.undo_hand(after,decode_receipt(encode(receipt))),final)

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


    def test_ledger_side_pots_buyins_late_join_and_leave(self):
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
        self.assertEqual([p['status'] for p in first['cells']], ['Folded','Won','Lost','Lost','Folded','—'])
        self.assertEqual([p['result'] for p in second['cells']], [0,4100,12200,3900,4800,None])
        self.assertEqual([p['status'] for p in second['cells']], ['Lost','Won 2','Won 1','Folded','Folded','—'])
        self.assertEqual([p['buyin'] for p in second['cells']], [5000,0,0,0,0,5000])
        self.assertNotIn('has_cashouts', second)
        self.assertEqual(next(p for p in g.players if p.id == 'D').balance,3900)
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

    def test_ledger_winner_labels_with_ties_and_unranked_side_pot(self):
        g = c.Game(players=(c.Player('A', 'A', 3000, 5000),
                            c.Player('B', 'B', 6000, 5000),
                            c.Player('C', 'C', 6000, 5000)))
        opened = c.start_hand(g)
        for kind, pid, value in [('raise_to', 'B', 3900),
                                 ('all_in', 'A', None),
                                 ('call', 'C', None),
                                 ('next_street', None, None),
                                 ('fold', 'C', None)]:
            opened = c.act(opened, c.Action(kind, pid, value))
        for ranks, expected in [({'A': 1}, ['Won 1', 'Won 2', 'Folded']),
                                ({'A': 1, 'B': 1}, ['Won 1', 'Won 1', 'Folded']),
                                ({'A': 2, 'B': 1}, ['Lost', 'Won', 'Folded'])]:
            with self.subTest(ranks=ranks):
                after, receipt = c.settle_hand(opened, ranks, seed=1)
                ledger = hand_ledger([snapshot(after, 'hand', receipt=receipt)], after)
                self.assertEqual([cell['status'] for cell in ledger['hands'][0]['cells']],
                                 expected)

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


class CustomBuyInStorageTests(unittest.TestCase):
    def test_legacy_and_custom_roundtrip(self):
        legacy = encode(c.Game())
        del legacy['buy_in_unit']
        self.assertEqual(decode_game(legacy), c.Game())
        g = c.set_buy_in_unit(c.Game(), 10000)
        self.assertEqual(decode_game(json.loads(json.dumps(encode(g)))), g)
        g = c.initiate_game(c.add_player(c.add_player(g, 'A', 'A'), 'B', 'B'))
        history = [snapshot(g, 'initiate', amount=g.buy_in_unit)]
        g = c.start_hand(g)
        g = c.act(g, c.Action('all_in', 'A'))
        g = c.act(g, c.Action('call', 'B'))
        g, receipt = c.settle_hand(g, {'B': 1}, seed=1)
        self.assertEqual(decode_receipt(json.loads(json.dumps(encode(receipt)))), receipt)
        history.append(snapshot(g, 'hand', receipt=receipt))
        g = c.buy_in(g, 'A', 20000)
        history.append(snapshot(g, 'buy_in', 'A', 20000))
        from game.services.storage import editable_buyins, edit_buyin
        self.assertEqual(editable_buyins(history, g)['A']['limit'], 20000)
        corrected, events = edit_buyin(history, g, 'A', 10000)
        self.assertEqual(corrected.players[0].balance, 10000)
        self.assertEqual(events[-1]['amount'], 10000)
        self.assertEqual(chart_data(events, corrected)[0]['points'][-1]['amount'], 10000)
        with self.assertRaises(c.GameError):
            edit_buyin(history, g, 'A', 5000)
