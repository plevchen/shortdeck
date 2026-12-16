from django.test import TestCase, Client
from django.urls import reverse
from game.models import Session
from game.services import calculations as c
from game.services.storage import encode, decode_game


class GameViewsTests(TestCase):
    def setUp(self):
        self.s=Session.objects.create(name='Test game',state=encode(c.Game()))

    def post(self, op, tab='home', version=None, **data):
        self.s.refresh_from_db()
        return self.client.post(reverse('change',args=[self.s.pk,tab]),
                                {'op':op,'version':self.s.version if version is None else version,**data},HTTP_HX_REQUEST='true')

    def game(self):
        self.s.refresh_from_db()
        return decode_game(self.s.state)

    def roster(self):
        for name in ('Alice','Bob','Carol'):
            self.assertEqual(self.post('add',tab='settings',name=name).status_code,200)
        self.assertEqual(self.post('initiate',tab='settings')['HX-Redirect'], reverse('home',args=[self.s.pk]))
        # Most existing tests need a funded session between hands.
        self.post('cancel')
        return [p.id for p in self.game().players]

    def test_remove_draft_player_and_hide_unfunded_totals(self):
        from game.services.storage import chart_data, hand_ledger
        for name in ('Alice', 'Bob', 'Carol'):
            self.post('add', tab='settings', name=name)
        a, b, cc = [p.id for p in self.game().players]
        page = self.client.get(reverse('settings', args=[self.s.pk]))
        self.assertContains(page, 'value="remove_player"', count=3)
        self.assertNotContains(page, 'value="leave"')
        self.assertNotContains(page, '>Stack</p>')
        self.assertNotContains(page, '>Bought in</p>')
        self.assertNotContains(page, '>Net points</p>')
        self.assertNotContains(page, '>Net converted</p>')
        self.assertNotContains(page, 'Cash out this player')
        response = self.post('remove_player', tab='settings', player=b)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([p.id for p in self.game().players], [a, cc])
        self.assertTrue(all(b not in e['players'] and e['player'] != b for e in self.s.history))
        self.assertEqual([p['id'] for p in chart_data(self.s.history, self.game())], [a, cc])
        self.assertEqual([p['id'] for p in hand_ledger(self.s.history, self.game())['columns']], [a, cc])
        self.post('add', tab='settings', name='Bob')
        self.assertEqual([p.name for p in self.game().players], ['Alice', 'Carol', 'Bob'])
        self.post('initiate', tab='settings')
        self.assertEqual(c.hand_view(self.game()).pot, 300)
        self.post('cancel')
        page = self.client.get(reverse('settings', args=[self.s.pk]))
        self.assertNotContains(page, 'value="remove_player"')
        self.assertContains(page, 'value="leave"', count=3)
        self.assertContains(page, '>Stack</p>', count=3)
        self.assertContains(page, '>Bought in</p>', count=3)
        self.assertContains(page, '>Net points</p>', count=3)
        self.assertNotContains(page, '>Net converted</p>')
        before = self.game()
        self.assertContains(self.post('remove_player', tab='settings', player=a),
                            'Players can only be removed before initiating the game.')
        self.assertEqual(self.game(), before)

    def test_compact_draft_setup_and_inline_initiation_error(self):
        url = reverse('settings', args=[self.s.pk])
        page = self.client.get(url)
        self.assertContains(page, 'New game setup')
        self.assertNotContains(page, 'Saved sessions')
        self.assertNotContains(page, 'hands completed')
        self.assertNotContains(page, 'Add at least two players')
        self.assertNotContains(page, 'aria-invalid="true"')
        html = page.content.decode()
        self.assertLess(html.index('Game settings'), html.index('Players &amp; seating'))
        self.assertLess(html.index('Players &amp; seating'), html.index('Start game'))

        for player_count in (0, 1):
            before = self.game()
            version = self.s.version
            response = self.post('initiate', tab='settings')
            self.assertContains(response, 'Add at least two players', count=1)
            self.assertContains(response, 'id="initiation-error"')
            self.assertContains(response, 'aria-invalid="true"')
            self.assertContains(response, 'aria-describedby="initiation-error"')
            self.assertContains(response, 'border-red-500 ring-2')
            self.assertNotContains(response, 'bg-red-50 p-4 font-medium')
            self.assertEqual(self.game(), before)
            self.assertEqual(self.s.version, version)
            self.assertEqual(len(self.game().players), player_count)
            response = self.post('add', tab='settings', name=f'Player {player_count + 1}')
            self.assertNotContains(response, 'aria-invalid="true"')
            self.assertNotContains(response, 'Add at least two players')

        response = self.post('initiate', tab='settings')
        self.assertEqual(response['HX-Redirect'], reverse('home', args=[self.s.pk]))
        self.assertEqual(c.hand_view(self.game()).pot, 200)
        page = self.client.get(url)
        self.assertContains(page, 'Saved sessions')
        self.assertNotContains(page, 'New game setup')
        self.assertNotContains(page, 'Minimum buy-in')

    def test_configurable_initial_settings(self):
        page = self.client.get(reverse('settings', args=[self.s.pk]))
        self.assertContains(page, 'Minimum buy-in')
        self.assertContains(page, 'name="op" value="buy_in_unit"')
        self.assertContains(page, 'name="op" value="ante"')
        self.assertNotContains(page, 'Starting stack:')
        self.post('buy_in_unit', tab='settings', amount=10000)
        self.post('ante', tab='settings', amount=300)
        self.assertEqual((self.game().buy_in_unit, self.game().ante), (10000, 300))
        self.assertContains(self.post('buy_in_unit', tab='settings', amount=155), 'multiple of 100')
        for name in ('A', 'B', 'C'):
            self.post('add', tab='settings', name=name)
        self.post('remove_player', tab='settings', player=self.game().players[-1].id)
        response = self.post('initiate', tab='settings')
        self.assertEqual(response['HX-Redirect'], reverse('home', args=[self.s.pk]))
        self.assertEqual(c.hand_view(self.game()).pot, 600)
        self.assertEqual(list(c.hand_view(self.game()).remaining.values()), [9700, 9700])
        self.assertEqual(self.s.history[-1]['amount'], 10000)
        self.post('cancel')
        page = self.client.get(reverse('settings', args=[self.s.pk]))
        self.assertNotContains(page, 'name="op" value="buy_in_unit"')
        self.assertContains(self.post('buy_in_unit', tab='settings', amount=5000),
                            'Minimum buy-in can only be changed before initiating')
        self.assertEqual(self.game().buy_in_unit, 10000)
        self.assertContains(self.client.get(reverse('home', args=[self.s.pk])),
                            'data-buy-in-unit="10000"')

    def test_initiation_opens_first_hand_and_redirects(self):
        for name in ('A', 'B', 'C', 'D', 'E', 'F'):
            self.post('add', tab='settings', name=name)
        response = self.post('initiate', tab='settings')
        url = reverse('home', args=[self.s.pk])
        self.assertEqual(response['HX-Redirect'], url)
        g = self.game()
        self.assertEqual(g.hands_played, 0)
        self.assertFalse(g.hand.final)
        self.assertEqual(c.hand_view(g).pot, 600)
        self.assertEqual(list(c.hand_view(g).remaining.values()), [4900] * 6)
        self.assertTrue(self.s.pending_seed)
        event = self.s.history[-1]
        self.assertEqual((event['kind'], event['hand'], event['amount']), ('initiate', 0, 5000))
        self.assertTrue(all(p['balance'] == 5000 for p in event['players'].values()))
        page = self.client.get(url)
        self.assertContains(page, 'Hand 1:')
        self.assertNotContains(page, 'Start hand')
        self.assertContains(page, 'Current pot')
        self.assertContains(page, '4900')

    def test_missing_side_pot_rank_highlights_only_eligible_players(self):
        from game.services.calculations import Player, Game, Action
        g = Game(players=tuple(Player(pid, pid, stack, 5000) for pid, stack in
                               [('A', 3700), ('B', 4800), ('C', 8000),
                                ('D', 4800), ('E', 3700)]))
        g = c.start_hand(g)
        for action in (Action('fold', 'A'), Action('all_in', 'B'),
                       Action('fold', 'C'), Action('all_in', 'D'), Action('all_in', 'E')):
            g = c.act(g, action)
        self.s.state = encode(g)
        self.s.save(update_fields=['state'])
        response = self.post('settle', rank_E=1)
        self.assertContains(response, 'Enter at least one winner rank for each contested pot.')
        rows = {r['id']: r for r in response.context['rows']}
        self.assertEqual({pid for pid, r in rows.items() if r['rank_missing']}, {'B', 'D'})
        self.assertEqual(rows['E']['rank_value'], '1')
        self.assertContains(response, 'aria-invalid="true"', count=2)
        self.assertEqual(self.game(), g)
        self.post('settle', rank_E=1, rank_B=2)
        self.assertEqual(self.game().hands_played, 1)

    def test_rank_gaps_are_inline_and_do_not_settle(self):
        g = c.Game(players=tuple(c.Player(pid, pid, 5000, 5000) for pid in 'ABCD'))
        g = c.act(c.start_hand(g), c.Action('fold', 'D'))
        self.s.state = encode(g)
        self.s.save(update_fields=['state'])
        version = self.s.version
        for ranks, message, missing in (
            ({'rank_A': 2}, 'Please provide winner rank 1.', {'B', 'C'}),
            ({'rank_A': 3}, 'Please provide winner ranks 1 and 2.', {'B', 'C'}),
            ({'rank_A': 1, 'rank_B': 3}, 'Please provide winner rank 2.', {'C'}),
            ({'rank_A': 2, 'rank_B': 3}, 'Please provide winner rank 1.', {'C'}),
        ):
            with self.subTest(ranks=ranks):
                response = self.post('settle', **ranks)
                self.assertContains(response, message)
                self.assertContains(response, 'id="settlement-error"')
                rows = {r['id']: r for r in response.context['rows']}
                self.assertEqual({pid for pid, r in rows.items() if r['rank_missing']}, missing)
                self.assertFalse(any(r['rank_invalid'] for r in rows.values()))
                for name, rank in ranks.items():
                    self.assertEqual(rows[name.removeprefix('rank_')]['rank_value'], str(rank))
                self.assertEqual(self.game(), g)
                self.assertEqual(self.s.version, version)
                self.assertEqual(self.s.history, [])
        self.post('settle', rank_A=2, rank_B=1, rank_C=1)
        self.assertEqual(self.game().hands_played, 1)
        self.assertEqual({p.id: p.balance for p in self.game().players},
                         {'A': 4900, 'B': 5100, 'C': 5100, 'D': 4900})

    def test_rank_gap_without_blank_fields_marks_higher_ranks(self):
        g = c.start_hand(c.Game(players=tuple(c.Player(pid, pid, 5000, 5000) for pid in 'ABC')))
        self.s.state = encode(g)
        self.s.save(update_fields=['state'])
        response = self.post('settle', rank_A=1, rank_B=3, rank_C=3)
        self.assertContains(response, 'Please provide winner rank 2.')
        self.assertContains(response, 'aria-invalid="true"', count=2)
        rows = {r['id']: r for r in response.context['rows']}
        self.assertEqual({pid for pid, r in rows.items() if r['rank_invalid']}, {'B', 'C'})
        self.assertEqual(self.game(), g)

    def test_home_settings_render(self):
        self.assertContains(self.client.get(reverse('home',args=[self.s.pk])), 'ShortDeck')
        self.assertContains(self.client.get(reverse('settings',args=[self.s.pk])), 'Players &amp; seating')
        self.roster()
        self.assertContains(self.client.get(reverse('home',args=[self.s.pk])), 'Alice')

    def test_hand_correction_settle_undo(self):
        a,b,cc=self.roster()
        self.post('start')
        self.post('action',kind='raise_to',player=a,amount=1000)
        self.post('action',kind='call',player=b)
        self.post('action',kind='fold',player=cc)
        self.post('edit',index=0,kind='raise_to',player=a,amount=2000)
        self.assertEqual(c.hand_view(self.game()).pot,4300)
        self.post('settle',**{f'rank_{b}':1})
        self.assertEqual([p.balance for p in self.game().players],[2900,7200,4900])
        self.assertEqual(self.game().hands_played,1)
        self.assertNotContains(self.client.get(reverse('home',args=[self.s.pk])), 'Latest settlement')
        self.assertContains(self.client.get(reverse('history',args=[self.s.pk])), 'Hand 1')
        self.s.refresh_from_db()
        seed=self.s.last_receipt['seed']
        self.post('undo_hand')
        self.assertEqual(self.game().hands_played,0)
        self.assertEqual(c.hand_view(self.game()).pot,4300)
        self.s.refresh_from_db()
        self.assertEqual(int(self.s.pending_seed),seed)
        self.post('settle',**{f'rank_{b}':1})
        self.assertEqual(self.game().hands_played,1)
        self.s.refresh_from_db()
        self.assertEqual(self.s.last_receipt['seed'],seed)

    def test_minimum_reraise_input_and_server_validation(self):
        a, b, cc = self.roster()
        self.post('start')
        response = self.post('action', kind='raise_to', player=a, amount=1000)
        rows = {r['id']: r for r in response.context['rows']}
        self.assertEqual(rows[b]['suggested_raise'], 2000)
        self.assertContains(response, 'min="2000" max="4900"')
        before = self.game()
        response = self.post('action', kind='raise_to', player=b, amount=1100)
        self.assertContains(response, 'Minimum raise-to amount is 2,000')
        self.assertEqual(self.game(), before)
        response = self.post('action', kind='raise_to', player=b, amount=2500)
        rows = {r['id']: r for r in response.context['rows']}
        self.assertEqual(rows[a]['suggested_raise'], 4000)
        self.assertTrue(rows[a]['can_raise'])

    def test_short_all_in_and_capped_short_raise_controls(self):
        g = c.Game(players=(c.Player('A', 'A', 1500, 5000),
                            c.Player('B', 'B', 8500, 5000)))
        g = c.act(c.start_hand(g), c.Action('raise_to', 'A', 1000))
        self.s.state = encode(g)
        self.s.save(update_fields=['state'])
        page = self.client.get(reverse('home', args=[self.s.pk]))
        b = next(r for r in page.context['rows'] if r['id'] == 'B')
        self.assertEqual(b['suggested_raise'], 2000)
        self.assertEqual(b['max_raise'], 1400)
        self.assertFalse(b['can_raise'])
        self.assertTrue(b['can_all_in'])
        self.assertTrue(b['all_in_capped'])
        self.assertContains(page, 'name="amount" value="1400"')
        response = self.post('action', kind='raise_to', player='B', amount=1400)
        self.assertEqual(c.hand_view(self.game()).remaining['B'], 7000)
        a = next(r for r in response.context['rows'] if r['id'] == 'A')
        self.assertFalse(a['can_raise'])
        self.assertFalse(a['can_all_in'])
        self.assertEqual(a['to_call'], 400)

    def test_short_all_in_restricts_only_players_who_already_acted(self):
        g = c.Game(players=(c.Player('A', 'A', 10000, 10000),
                            c.Player('B', 'B', 1500, 5000),
                            c.Player('C', 'C', 10000, 10000),
                            c.Player('D', 'D', 3500)))
        g = c.act(c.start_hand(g), c.Action('raise_to', 'A', 1000))
        self.s.state = encode(g)
        self.s.save(update_fields=['state'])
        page = self.client.get(reverse('home', args=[self.s.pk]))
        rows = {r['id']: r for r in page.context['rows']}
        self.assertFalse(rows['B']['can_raise'])
        self.assertTrue(rows['B']['can_all_in'])
        self.assertFalse(rows['B']['all_in_capped'])
        response = self.post('action', kind='all_in', player='B')
        rows = {r['id']: r for r in response.context['rows']}
        self.assertEqual(rows['C']['suggested_raise'], 2400)
        self.assertFalse(rows['A']['can_raise'])
        self.assertFalse(rows['A']['can_all_in'])
        self.assertTrue(rows['C']['can_raise'])
        self.assertEqual(rows['A']['to_call'], 400)

    def test_stale_write_and_invalid_bet(self):
        a,b,cc=self.roster()
        self.post('start')
        before=self.game()
        revision=self.s.version
        self.assertContains(self.post('action',kind='raise_to',player=a,amount=20000), 'Maximum raise-to amount')
        self.assertEqual(self.game(),before)
        self.assertEqual(self.s.version,revision)
        self.post('action',kind='raise_to',player=a,amount=500)
        current=self.game()
        self.assertContains(self.post('action',version=revision,kind='call',player=b),'The game changed')
        self.assertEqual(self.game(),current)

    def test_final_round_and_seating(self):
        a,b,cc=self.roster()
        self.post('reorder',tab='settings',order=','.join([cc,b,a]))
        self.assertEqual([p.id for p in self.game().players],[cc,b,a])
        self.post('start')
        self.post('action',kind='fold',player=a)
        self.post('action',kind='fold',player=b)
        self.post('settle')
        self.assertEqual([p.balance for p in self.game().players],[5200,4900,4900])
        self.post('start_final')
        self.assertEqual(c.hand_view(self.game()).pot,10000)
        self.post('settle',**{f'rank_{cc}':1})
        self.assertEqual([p.balance for p in self.game().players],[15000,0,0])

    def test_departed_player_final_rank_and_transfers(self):
        g = c.Game(players=(c.Player('A','A',6500,5000),
                            c.Player('B','B',3500,5000)))
        g = c.leave_player(g,'B')
        self.s.state = encode(g)
        self.s.save(update_fields=['state'])
        response = self.client.get(reverse('home',args=[self.s.pk]))
        self.assertTrue(response.context['can_final'])
        response = self.post('start_final')
        self.assertContains(response,'name="rank_B"')
        self.assertContains(response,'Final only')
        self.assertEqual(response.context['pot'],5000)
        response = self.post('settle',rank_B=1)
        self.assertContains(response,'id="final-results"')
        self.assertEqual(self.game().players[1].balance,5000)
        self.assertEqual(self.game().players[1].cashed_out,0)
        self.assertEqual(sum(p.net for p in self.game().players),0)

    def test_leave_retains_stack_and_rejoin_without_buyin(self):
        a,b,f = self.roster()
        self.post('leave',tab='settings',player=f)
        self.assertEqual(self.game().players[2].balance,5000)
        self.assertEqual(self.game().players[2].cashed_out,0)
        self.post('start')
        self.assertEqual(c.hand_view(self.game()).pot,200)
        self.assertNotIn(f,c.hand_view(self.game()).live)
        self.post('settle',**{f'rank_{a}':1})
        page = self.client.get(reverse('history',args=[self.s.pk]))
        self.assertNotContains(page,'Cash-outs after')
        self.assertEqual(page.context['ledger']['hands'][0]['cells'][2]['result'],5000)
        self.post('rejoin',tab='settings',player=f)
        self.assertEqual(self.game().players[2].balance,5000)
        self.assertEqual(self.game().players[2].bought_in,5000)
        self.post('start')
        self.assertEqual(c.hand_view(self.game()).contributions[f],100)

    def test_initiation_and_offline_assets(self):
        response = self.client.get(reverse('settings',args=[self.s.pk]))
        for asset in ('tailwind.js','htmx.js','sortable.js','plotly.js'):
            self.assertContains(response, '/static/game/' + asset)
        self.assertNotContains(response, 'cdn.jsdelivr.net')
        self.assertNotContains(response, 'All amounts in chips')
        self.assertContains(self.post('initiate',tab='settings'), 'Add at least two')
        self.post('add',tab='settings',name='Alice',amount=20000)
        self.assertEqual(self.game().players[0].balance,0)
        self.assertContains(self.post('buy_in',tab='settings',player=self.game().players[0].id,amount=5000), 'Initiate the game')
        self.post('add',tab='settings',name='Bob')
        self.assertEqual(self.post('ante',tab='settings',amount=200).status_code,200)
        self.assertEqual(self.game().ante,200)
        self.post('ante',tab='settings',amount=100)
        self.post('initiate',tab='settings')
        g=self.game()
        self.assertEqual([p.balance for p in g.players],[5000,5000])
        self.assertEqual(g.ante,100)
        self.assertIsNotNone(g.hand)
        self.assertEqual(c.hand_view(g).pot, 200)
        self.assertEqual(list(c.hand_view(g).remaining.values()), [4900, 4900])
        self.assertContains(self.post('initiate',tab='settings'), 'Complete or cancel the open hand first')
        self.assertEqual(self.game(),g)
        self.post('cancel')
        g = self.game()
        self.assertContains(self.post('initiate',tab='settings'), 'already been initiated')
        self.assertEqual(self.game(),g)
        self.post('add',tab='settings',name='Late arrival')
        late=self.game().players[-1]
        self.assertEqual(late.balance,0)
        self.post('buy_in',tab='settings',player=late.id,amount=5000)
        self.assertEqual(self.game().players[-1].balance,5000)

    def test_csrf_required(self):
        client=Client(enforce_csrf_checks=True)
        response=client.post(reverse('change',args=[self.s.pk,'home']),{'op':'start','version':0})
        self.assertEqual(response.status_code,403)

    def test_row_status_and_reopening_after_raise(self):
        from game.views import context
        a, b, cc = self.roster()
        self.post('start')

        def row(pid):
            self.s.refresh_from_db()
            return next(r for r in context(self.s, 'home')['rows'] if r['id'] == pid)

        self.assertTrue(row(a)['show_actions'])
        self.post('action', kind='check', player=a)
        self.assertEqual(row(a)['action_status'], 'Checked')
        self.assertFalse(row(a)['show_actions'])
        self.assertEqual(row(a)['edit_action']['index'], 0)
        self.post('action', kind='raise_to', player=b, amount=500)
        self.assertEqual(row(b)['action_status'], 'Raised')
        self.assertFalse(row(b)['show_actions'])
        self.assertTrue(row(a)['show_actions'])
        self.assertEqual(row(a)['to_call'], 500)
        self.post('action', kind='call', player=a)
        self.assertEqual(row(a)['action_status'], 'Called')
        self.post('action', kind='fold', player=cc)
        self.assertEqual(row(cc)['action_status'], 'Folded')
        self.assertEqual(row(cc)['edit_action']['index'], 3)
        self.post('action', kind='next_street')
        self.assertTrue(row(a)['show_actions'])
        self.assertTrue(row(b)['show_actions'])
        self.assertEqual(row(cc)['action_status'], 'Folded')
        self.post('action', kind='all_in', player=b)
        self.assertEqual(row(b)['action_status'], 'All-in')
        self.assertFalse(row(b)['show_actions'])
        self.assertEqual(row(b)['edit_action']['index'], 5)
        self.post('edit', index=5, kind='raise_to', player=b, amount=1000)
        self.assertEqual(row(b)['action_status'], 'Raised')
        self.assertEqual(row(a)['to_call'], 1000)
        self.assertTrue(row(a)['show_actions'])

    def test_fold_correction_restores_buttons(self):
        from game.views import context
        a, b, cc = self.roster()
        self.post('start')
        response = self.post('action', kind='fold', player=a)
        self.assertContains(response, 'data-home-action-editor')
        self.assertContains(response, 'data-home-action-cancel')
        self.assertContains(response, 'name="index" value="0"')
        self.assertNotContains(response, '?edit=0#action-editor-0')
        self.assertNotContains(response, 'id="action-editor-0"')
        history = self.client.get(reverse('history', args=[self.s.pk]) + '?edit=0')
        self.assertContains(history, 'id="action-editor-0"')
        self.assertContains(history, 'Current hand 1')
        self.post('delete_action', tab='history', index=0)
        self.s.refresh_from_db()
        row = next(r for r in context(self.s, 'home')['rows'] if r['id'] == a)
        self.assertTrue(row['show_actions'])
        self.assertFalse(row['folded'])
        self.assertEqual(row['action_status'], '')

    def test_home_inline_raise_correction_replays_later_call(self):
        a, b, cc = self.roster()
        self.post('start')
        self.post('action', kind='raise_to', player=a, amount=500)
        self.post('action', kind='call', player=b)
        response = self.post('edit', index=0, kind='raise_to', player=a, amount=1000)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['tab'], 'home')
        self.assertFalse(response.has_header('HX-Redirect'))
        view = c.hand_view(self.game())
        self.assertEqual(view.street_bets[a], 1000)
        self.assertEqual(view.street_bets[b], 1000)
        self.assertEqual(view.remaining[a], 3900)
        self.assertEqual(view.remaining[b], 3900)
        self.assertContains(response, 'data-original-amount="1000"')

    def test_home_inline_invalid_correction_preserves_editor_and_game(self):
        a, b, cc = self.roster()
        self.post('start')
        self.post('action', kind='check', player=a)
        self.post('action', kind='check', player=b)
        before = self.game()
        version = self.s.version
        response = self.post('edit', index=0, kind='raise_to', player=a, amount=500)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['tab'], 'home')
        self.assertEqual(self.game(), before)
        self.assertEqual(self.s.version, version)
        row = next(r for r in response.context['rows'] if r['id'] == a)
        self.assertEqual(row['action_edit_kind'], 'raise_to')
        self.assertEqual(row['action_edit_value'], '500')
        self.assertIn('Cannot check while facing a bet', row['action_edit_error'])
        self.assertContains(response, 'Cannot check while facing a bet', count=1)
        self.assertContains(response, 'data-home-action-error')
        self.assertEqual(response.context['error'], '')

    def test_home_inline_fold_correction_saves_without_deleting_action(self):
        a, b, cc = self.roster()
        self.post('start')
        self.post('action', kind='fold', player=a)
        response = self.post('edit', index=0, kind='check', player=a)
        self.assertEqual(response.context['tab'], 'home')
        self.assertEqual(self.game().hand.actions, (c.Action('check', a),))
        self.assertFalse(a in c.hand_view(self.game()).folded)

    def test_start_renders_all_betting_buttons(self):
        self.roster()
        response = self.post('start')
        for kind in ('fold', 'check', 'raise_to', 'all_in'):
            self.assertContains(response, f'name="kind" value="{kind}"', count=3)
        self.assertNotContains(response, 'id="progress-legend"')
        self.assertNotContains(response, 'Enter 1 for the winner')
        self.assertContains(response, 'placeholder="Rank"', count=3)

    def test_player_row_with_older_view_context(self):
        from django.template.loader import render_to_string
        from game.views import context
        self.roster()
        self.post('start')
        self.s.refresh_from_db()
        ctx = context(self.s, 'home')
        ctx['r'] = ctx['rows'][0].copy()
        for key in ('show_actions', 'action_status', 'edit_action'):
            ctx['r'].pop(key, None)
        ctx['change_url'] = reverse('change', args=[self.s.pk, 'home'])
        html = render_to_string('game/player_row.html', ctx)
        self.assertIn('name="kind" value="fold"', html)
        self.assertIn('name="kind" value="check"', html)

    def test_delete_session_requires_confirmation_and_current_version(self):
        self.roster()
        other = Session.objects.create(name='Keep this', state=encode(c.Game()))
        url = reverse('change', args=[self.s.pk, 'settings'])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertContains(self.post('delete_session', tab='settings'), 'Confirm session deletion')
        self.assertContains(self.post('delete_session', tab='settings', version=0, confirm_delete='yes'), 'The game changed')
        self.assertContains(self.post('delete_session', confirm_delete='yes'), 'Delete sessions from Settings')
        self.assertTrue(Session.objects.filter(pk=self.s.pk).exists())
        response = self.post('delete_session', tab='settings', confirm_delete='yes')
        self.assertEqual(response['HX-Redirect'], reverse('settings', args=[other.pk]))
        self.assertFalse(Session.objects.filter(pk=self.s.pk).exists())
        self.assertTrue(Session.objects.filter(pk=other.pk).exists())

    def test_delete_last_session_creates_empty_replacement(self):
        old_pk = self.s.pk
        response = self.post('delete_session', tab='settings', confirm_delete='yes')
        replacement = Session.objects.get()
        self.assertNotEqual(replacement.pk, old_pk)
        self.assertEqual(decode_game(replacement.state), c.Game())
        self.assertEqual(response['HX-Redirect'], reverse('settings', args=[replacement.pk]))

    def test_completed_final_game_payment_screen_and_lock(self):
        a,b,cc = self.roster()
        self.post('start')
        self.post('action', kind='fold', player=a)
        self.post('action', kind='fold', player=b)
        self.post('settle')
        self.assertNotContains(self.client.get(reverse('home', args=[self.s.pk])), 'id="final-results"')
        self.post('start_final')
        response = self.post('settle', **{f'rank_{cc}': 1})
        self.assertContains(response, 'id="final-results"')
        self.assertContains(response, 'To Carol:', count=2)
        self.assertNotContains(response, 'Left table')
        self.assertNotContains(response, 'name="op" value="start"')
        self.assertNotContains(response, 'name="op" value="start_final"')
        self.assertNotContains(response, 'Current pot')
        self.assertNotContains(response, 'placeholder="Rank"')
        self.assertContains(response, 'name="op" value="undo_hand"')
        from game.views import context
        self.s.refresh_from_db()
        ctx = context(self.s, 'home')
        self.assertTrue(ctx['finished'])
        self.assertEqual([r['net'] for r in ctx['rows']], [-5000, -5000, 10000])
        self.assertEqual([r['payments'] for r in ctx['rows']], [
            [{'name': 'Carol', 'amount': 5000}], [{'name': 'Carol', 'amount': 5000}], []])
        self.assertContains(self.client.get(reverse('home', args=[self.s.pk])), 'id="final-results"')
        settings = self.client.get(reverse('settings', args=[self.s.pk]))
        self.assertNotContains(settings, 'name="op" value="add"')
        self.assertNotContains(settings, 'name="op" value="buy_in"')
        self.assertNotContains(settings, 'name="op" value="start_final"')
        before = self.game()
        for op, data in [('start', {}), ('start_final', {}), ('buy_in', {'player': a, 'amount': 5000}),
                         ('leave', {'player': cc}), ('add', {'name': 'Late player'})]:
            self.assertContains(self.post(op, **data), 'Game completed.')
            self.assertEqual(self.game(), before)
        response = self.post('undo_hand')
        self.assertNotContains(response, 'id="final-results"')
        self.assertTrue(self.game().hand.final)
        self.assertContains(response, 'placeholder="Rank"')
        response = self.post('settle', **{f'rank_{a}': 1})
        self.assertContains(response, 'id="final-results"')
        self.assertContains(response, 'To Alice:')

    def test_automatic_daily_session_names(self):
        from datetime import datetime, timezone as utc
        from game.views import context

        def at(session, when):
            Session.objects.filter(pk=session.pk).update(created_at=when)
            session.refresh_from_db()

        # Asia/Atyrau is UTC+5: these two UTC dates share one local date.
        at(self.s, datetime(2026, 12, 11, 20, tzinfo=utc.utc))
        other = Session.objects.create(name='Old custom name', state=encode(c.Game()))
        at(other, datetime(2026, 12, 12, 8, tzinfo=utc.utc))
        third = Session.objects.create(name='Another custom name', state=encode(c.Game()))
        at(third, datetime(2026, 12, 12, 9, tzinfo=utc.utc))
        tomorrow = Session.objects.create(name='Different day', state=encode(c.Game()))
        at(tomorrow, datetime(2026, 12, 12, 20, tzinfo=utc.utc))

        def label(session):
            return context(session, 'settings')['session_display_name']

        self.assertEqual(label(self.s), 'Dec 12, 2026 #1')
        self.assertEqual(label(other), 'Dec 12, 2026 #2')
        self.assertEqual(label(third), 'Dec 12, 2026 #3')
        self.assertEqual(label(tomorrow), 'Dec 13, 2026')
        self.client.post(reverse('change', args=[other.pk, 'settings']),
                         {'op': 'delete_session', 'version': other.version, 'confirm_delete': 'yes'},
                         HTTP_HX_REQUEST='true')
        self.assertEqual(label(third), 'Dec 12, 2026 #2')
        self.post('delete_session', tab='settings', confirm_delete='yes')
        self.assertEqual(label(third), 'Dec 12, 2026')
        self.assertEqual(label(tomorrow), 'Dec 13, 2026')
        self.assertEqual(third.name, 'Another custom name')
        self.assertEqual(decode_game(third.state), c.Game())

    def test_create_session_ignores_custom_name(self):
        from game.views import default_name
        response = self.client.post(reverse('new_session'), {'name': 'Custom'},
                                    HTTP_HX_REQUEST='true')
        created = Session.objects.latest('pk')
        self.assertEqual(created.name, default_name())
        self.assertEqual(response['HX-Redirect'], reverse('settings', args=[created.pk]))
        self.assertContains(self.post('session_name', tab='settings', name='Custom'), 'Unknown operation.')

    def test_simplified_settings(self):
        self.roster()
        response = self.client.get(reverse('settings', args=[self.s.pk]))
        self.assertNotContains(response, 'New game name')
        self.assertNotContains(response, 'name="op" value="session_name"')
        self.assertNotContains(response, 'name="op" value="start_final"')
        self.assertContains(response, 'id="session-create-confirmation"')
        self.assertContains(response, 'name="op" value="ante"')
        self.assertContains(self.client.get(reverse('home', args=[self.s.pk])),
                            'name="op" value="start_final"')

    def test_delete_saved_session_from_another_selected_session(self):
        self.roster()
        other = Session.objects.create(name='Old game', state=encode(c.Game()), version=7)
        self.s.refresh_from_db()
        before = self.s.state
        url = reverse('settings', args=[self.s.pk])
        page = self.client.get(url)
        self.assertContains(page, f'id="session-delete-confirmation-{other.pk}"')
        self.assertContains(page, f'name="delete_session_id" value="{other.pk}"')
        self.assertContains(page, f'name="version" value="{other.version}"')

        stale = self.post('delete_session', tab='settings', version=6,
                          delete_session_id=other.pk, confirm_delete='yes')
        self.assertContains(stale, 'The game changed')
        self.assertTrue(Session.objects.filter(pk=other.pk).exists())
        unconfirmed = self.post('delete_session', tab='settings', version=7,
                                delete_session_id=other.pk)
        self.assertContains(unconfirmed, 'Confirm session deletion')
        response = self.post('delete_session', tab='settings', version=7,
                             delete_session_id=other.pk, confirm_delete='yes')
        self.assertEqual(response['HX-Redirect'], url)
        self.assertFalse(Session.objects.filter(pk=other.pk).exists())
        self.s.refresh_from_db()
        self.assertEqual(self.s.state, before)
        self.assertNotContains(self.client.get(url), f'id="session-delete-confirmation-{other.pk}"')



    def test_history_ledger_and_read_only_completed_hands(self):
        a, b, cc = self.roster()
        self.post('start')
        self.post('action', kind='fold', player=a)
        self.post('action', kind='fold', player=b)
        self.post('settle')
        url = reverse('history', args=[self.s.pk])
        response = self.client.get(url)
        self.assertContains(response, 'Hand 1')
        self.assertContains(response, 'Buy-ins after')
        self.assertContains(response, 'Folded')
        self.assertContains(response, 'Won')
        self.assertNotContains(response, 'id="progress-chart"')
        self.assertNotContains(response, 'id="action-history"')
        before = self.game()
        self.assertContains(self.post('start', tab='history'), 'Only current-hand action corrections')
        self.assertEqual(self.game(), before)
        self.post('undo_hand')
        self.assertContains(self.client.get(url), 'No completed hands yet.')

    def test_edit_buyin_between_hands_and_hide_in_pot(self):
        a, b, cc = self.roster()
        self.post('start')
        self.post('action', kind='all_in', player=a)
        self.post('action', kind='call', player=b)
        self.post('action', kind='fold', player=cc)
        self.post('settle', **{f'rank_{b}': 1})
        response = self.post('buy_in', player=a, amount=10000)
        self.assertContains(response, 'Edit buy-in')
        self.assertNotContains(response, '>In pot</th>')
        self.s.refresh_from_db()
        old_count = len(self.s.history)
        old_version = self.s.version
        response = self.post('edit_buy_in', player=a, amount=5000)
        self.assertContains(response, 'Edit buy-in')
        self.assertEqual(self.game().players[0].balance, 5000)
        self.assertEqual(self.game().players[0].bought_in, 10000)
        self.assertEqual(len(self.s.history), old_count)
        self.assertEqual(self.s.history[-1]['amount'], 5000)
        self.assertContains(self.post('edit_buy_in', player=a, amount=10000,
                                      version=old_version), 'The game changed')
        response = self.post('start')
        self.assertContains(response, '>In pot</th>')
        self.assertNotContains(response, 'Edit buy-in')
        self.assertContains(self.post('edit_buy_in', player=a, amount=10000),
                            'Finish or cancel the open hand first.')

    def test_buyin_errors_are_inline_and_preserve_amount(self):
        a, b, cc = self.roster()
        self.post('start')
        self.post('action', kind='all_in', player=a)
        self.post('action', kind='call', player=b)
        self.post('action', kind='fold', player=cc)
        self.post('settle', **{f'rank_{b}': 1})
        before = self.game()
        response = self.post('buy_in', player=a, amount=25000)
        self.assertEqual(response.context['error'], '')
        row = next(r for r in response.context['rows'] if r['id'] == a)
        self.assertEqual(row['buyin_value'], '25000')
        self.assertContains(response, 'Maximum buy-in is 10,000 chips.')
        self.assertContains(response, 'aria-invalid="true"')
        self.assertEqual(self.game(), before)
        self.post('buy_in', player=a, amount=10000)
        before = self.game()
        response = self.post('edit_buy_in', player=a, amount=25000)
        self.assertEqual(response.context['error'], '')
        row = next(r for r in response.context['rows'] if r['id'] == a)
        self.assertEqual(row['buyin_value'], '25000')
        self.assertContains(response, 'Maximum buy-in is 10,000 chips.')
        self.assertContains(response, 'aria-invalid="true"')
        self.assertEqual(self.game(), before)
        response = self.post('edit_buy_in', player=a, amount=5000)
        self.assertEqual(response.context['error'], '')
        self.assertNotContains(response, 'aria-invalid="true"')
        self.assertEqual(self.game().players[0].balance, 5000)

    def test_conversion_rate_setup_and_final_display(self):
        page = self.client.get(reverse('settings', args=[self.s.pk]))
        self.assertContains(page, 'Conversion rate')
        self.assertContains(page, 'name="op" value="conversion_rate"')
        self.assertContains(self.post('conversion_rate', tab='settings', amount=0),
                            'Conversion rate must be a positive whole number.')
        self.post('conversion_rate', tab='settings', amount=20)
        self.assertEqual(self.game().conversion_rate, 20)
        a, b, cc = self.roster()
        self.assertNotContains(self.client.get(reverse('settings', args=[self.s.pk])),
                               'name="op" value="conversion_rate"')
        self.assertContains(self.post('conversion_rate', tab='settings', amount=10),
                            'Conversion rate can only be changed before initiating')
        self.post('start')
        self.post('action', kind='fold', player=a)
        self.post('action', kind='fold', player=b)
        self.post('settle')
        self.post('start_final')
        response = self.post('settle', **{f'rank_{cc}': 1})
        for heading in ('Player', 'Stack', 'Bought in', 'Net points', 'Net converted', 'Transfers'):
            self.assertContains(response, f'>{heading}</th>')
        self.assertContains(response, 'data-chips data-signed>10000</td>')
        self.assertContains(response, 'data-chips data-signed>-5000</td>', count=2)
        self.assertContains(response, '>+500</td>')
        self.assertContains(response, '>-250</td>', count=2)
        self.assertContains(response, '>250</span>', count=4)
        self.assertEqual([p.net for p in self.game().players], [-5000, -5000, 10000])
        settings_url = reverse('settings', args=[self.s.pk])
        page = self.client.get(settings_url)
        self.assertContains(page, '>Net points</p>', count=3)
        self.assertContains(page, '>Net converted</p>', count=3)
        self.assertContains(page, '>+500</p>')
        self.assertContains(page, '>-250</p>', count=2)
        self.post('undo_hand')
        self.assertEqual(self.game().conversion_rate, 20)
        self.assertNotContains(self.client.get(settings_url), '>Net converted</p>')
        self.assertNotContains(self.client.get(reverse('home', args=[self.s.pk])), 'id="final-results"')
