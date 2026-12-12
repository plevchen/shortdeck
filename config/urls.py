from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.views import LogoutView
from django.urls import include, path
from game.auth_views import OperatorLoginView

urlpatterns = [
    path('login/', login_not_required(OperatorLoginView.as_view()), name='login'),
    path('logout/', LogoutView.as_view(), name='logout'),
    path('', include('game.urls')),
]
