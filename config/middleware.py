from django.conf import settings
from django.contrib.auth.middleware import LoginRequiredMiddleware
from django.http import HttpResponse
from django.shortcuts import resolve_url
from django.utils.cache import add_never_cache_headers


class PrivateAppMiddleware(LoginRequiredMiddleware):
    """Require authentication for every view unless explicitly public."""
    def process_view(self, request, view_func, view_args, view_kwargs):
        if not settings.POKER_REQUIRE_LOGIN:
            return None
        return super().process_view(request, view_func, view_args, view_kwargs)

    def handle_no_permission(self, request, view_func):
        # Never swap the login page into the HTMX workspace or replay a POST.
        if request.headers.get('HX-Request') == 'true':
            return HttpResponse(headers={'HX-Redirect': resolve_url(settings.LOGIN_URL)})
        if request.method not in ('GET', 'HEAD'):
            from django.shortcuts import redirect
            return redirect(settings.LOGIN_URL)
        return super().handle_no_permission(request, view_func)

    def process_response(self, request, response):
        if settings.POKER_REQUIRE_LOGIN:
            add_never_cache_headers(response)
        return response
