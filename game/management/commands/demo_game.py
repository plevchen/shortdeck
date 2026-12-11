from django.core.management.base import BaseCommand
from game.models import Session
from game.services import calculations as c
from game.services.storage import encode, snapshot


class Command(BaseCommand):
    help = 'Create a separate sample session; never modifies existing sessions.'

    def handle(self, *args, **options):
        g = c.Game()
        history = []
        for pid, name in [('A','Alice'),('B','Bob'),('C','Carol'),('D','David'),('E','Emma')]:
            g = c.add_player(g, pid, name)
            history.append(snapshot(g, 'join', pid))
        g = c.initiate_game(g)
        history.append(snapshot(g, 'initiate', amount=c.BUY_IN_UNIT))
        for i, winner in enumerate(['A','B','A','D','E','B','C','D']):
            g = c.start_hand(g)
            g = c.act(g, c.Action('raise_to','A',200))
            for p in ('B','C','D','E'):
                g = c.act(g, c.Action('call',p))
            g, receipt = c.settle_hand(g, {winner:1}, seed=i)
            history.append(snapshot(g,'hand',receipt=receipt))
        s = Session.objects.create(name='Demo · five players',state=encode(g), history=history,last_receipt=encode(receipt))
        self.stdout.write(self.style.SUCCESS(f'Created demo: http://127.0.0.1:8000/game/{s.pk}/'))
