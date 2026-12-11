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
            self.assertEqual(self.post('add',tab='settings',name=name,amount=10000).status_code,200)
        return [p.id for p in self.game().players]

    def test_home_settings_render(self):
        self.assertContains(self.client.get(reverse('home',args=[self.s.pk])), 'PokerChips')
        self.assertContains(self.client.get(reverse('settings',args=[self.s.pk])), 'Players & seating')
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
        self.assertEqual([p.balance for p in self.game().players],[7900,12200,9900])
        self.assertEqual(self.game().hands_played,1)
        self.assertContains(self.client.get(reverse('home',args=[self.s.pk])), 'Latest settlement')
        seed=self.s.last_receipt['seed']
        self.post('undo_hand')
        self.assertEqual(self.game().hands_played,0)
        self.assertEqual(c.hand_view(self.game()).pot,4300)
        self.assertEqual(int(self.s.pending_seed),seed)
        self.post('settle',**{f'rank_{b}':1})
        self.assertEqual(self.game().hands_played,1)
        self.assertEqual(self.s.last_receipt['seed'],seed)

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
        self.assertEqual([p.balance for p in self.game().players],[10200,9900,9900])
        self.post('start_final')
        self.assertEqual(c.hand_view(self.game()).pot,10000)
        self.post('settle',**{f'rank_{cc}':1})
        self.assertEqual([p.balance for p in self.game().players],[20000,5000,5000])

    def test_csrf_required(self):
        client=Client(enforce_csrf_checks=True)
        response=client.post(reverse('change',args=[self.s.pk,'home']),{'op':'start','version':0})
        self.assertEqual(response.status_code,403)
