from hashlib import sha256
from django.conf import settings
from django.contrib.auth.views import LoginView
from django.core.cache import cache


class OperatorLoginView(LoginView):
    template_name = 'game/login.html'

    def post(self, request, *args, **kwargs):
        # Small per-IP throttle; the service intentionally uses one Gunicorn worker.
        # Railway's HTTP edge supplies X-Real-IP. Local requests use REMOTE_ADDR.
        ip = request.META.get('REMOTE_ADDR', 'unknown')
        if settings.ON_RAILWAY:
            ip = request.META.get('HTTP_X_REAL_IP') or ip
        key = 'poker-login:' + sha256(ip.encode()).hexdigest()
        cache.add(key, 0, timeout=15 * 60)
        try:
            attempts = cache.incr(key)
        except ValueError:
            cache.add(key, 1, timeout=15 * 60)
            attempts = 1
        if attempts > 10:
            return self.render_to_response(self.get_context_data(
                form=self.get_form_class()(), throttled=True), status=429)
        response = super().post(request, *args, **kwargs)
        if response.status_code == 302:
            cache.delete(key)
        return response
