from datetime import timedelta
from unittest.mock import patch
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from game.models import Session
from game.services import calculations as c
from game.services.storage import encode, decode_game


@override_settings(POKER_REQUIRE_LOGIN=True, POKER_KEEPALIVE_ENABLED=True)
class DeploymentTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(username='operator', password='A-strong-test-password-31!')
        self.s = Session.objects.create(name='Test', state=encode(c.Game()))

    def test_all_private_routes_and_htmx(self):
        for name, args in [('index', []), ('home', [self.s.pk]), ('history', [self.s.pk]), ('settings', [self.s.pk]), ('history_csv', [self.s.pk]), ('heartbeat', [self.s.pk])]:
            response = self.client.get(reverse(name, args=args))
            self.assertEqual(response.status_code, 302)
            self.assertTrue(response.url.startswith('/login/'))
        for name, args in [('new_session', []), ('change', [self.s.pk, 'settings'])]:
            response = self.client.post(reverse(name, args=args), {'op': 'add', 'name': 'X', 'version': 0}, HTTP_HX_REQUEST='true')
            self.assertEqual(response['HX-Redirect'], '/login/')
        self.s.refresh_from_db()
        self.assertEqual(self.s.version, 0)
        self.assertEqual(Session.objects.count(), 1)

    def test_login_logout_csrf_and_no_cache(self):
        client = Client(enforce_csrf_checks=True)
        login = reverse('login')
        self.assertEqual(client.get(login).status_code, 200)
        self.assertEqual(client.post(login, {'username': 'operator', 'password': 'A-strong-test-password-31!'}).status_code, 403)
        token = client.cookies[settings.CSRF_COOKIE_NAME].value
        self.assertEqual(client.post(login, {'username': 'operator', 'password': 'A-strong-test-password-31!', 'csrfmiddlewaretoken': token}).status_code, 302)
        response = client.get(reverse('home', args=[self.s.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(client.get(reverse('logout')).status_code, 405)
        token = client.cookies[settings.CSRF_COOKIE_NAME].value
        self.assertEqual(client.post(reverse('logout'), {'csrfmiddlewaretoken': token}).status_code, 302)
        self.assertEqual(client.get(reverse('home', args=[self.s.pk])).status_code, 302)

    def test_heartbeat_and_fixed_window(self):
        self.client.force_login(self.user)
        heartbeat = reverse('heartbeat', args=[self.s.pk])
        self.assertEqual(self.client.get(heartbeat).status_code, 410)
        url = reverse('change', args=[self.s.pk, 'settings'])
        def post(op, **data):
            self.s.refresh_from_db()
            return self.client.post(url, {'version': self.s.version, 'op': op, **data})
        post('add', name='A'); post('add', name='B'); post('initiate')
        self.s.refresh_from_db()
        event = next(e for e in self.s.history if e['kind'] == 'initiate')
        from datetime import datetime
        start = datetime.fromisoformat(event['initiated_at'])
        before = self.s.version
        self.assertEqual(self.client.get(heartbeat).status_code, 204)
        self.assertContains(self.client.get(reverse('home', args=[self.s.pk])), 'data-keepalive-url=')
        self.s.refresh_from_db()
        self.assertEqual(self.s.version, before)
        with patch('game.views.timezone.now', return_value=start + timedelta(hours=8)):
            self.assertEqual(self.client.get(heartbeat).status_code, 410)
            self.assertNotContains(self.client.get(reverse('home', args=[self.s.pk])), 'data-keepalive-url=')
        # Settle normal hand then final hand; keep-alive ceases after final settlement.
        g = decode_game(self.s.state)
        a, b = [p.id for p in g.players]
        post('action', kind='fold', player=a); post('settle')
        post('start_final'); post('settle', **{f'rank_{b}': 1})
        self.assertEqual(self.client.get(heartbeat).status_code, 410)

    def test_bootstrap_is_idempotent(self):
        with patch.dict('os.environ', {'POKER_USERNAME': 'newoperator', 'POKER_PASSWORD': 'G7d6x!nZ0S4b3T2h-strong'}):
            call_command('ensure_operator')
        user = get_user_model().objects.get(username='newoperator')
        self.assertTrue(user.check_password('G7d6x!nZ0S4b3T2h-strong'))
        with patch.dict('os.environ', {'POKER_USERNAME': 'newoperator', 'POKER_PASSWORD': ''}):
            call_command('ensure_operator')
        user.refresh_from_db()
        self.assertTrue(user.check_password('G7d6x!nZ0S4b3T2h-strong'))
