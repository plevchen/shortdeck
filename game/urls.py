from django.urls import path
from . import views
urlpatterns = [
    path('', views.index, name='index'),
    path('new/', views.new_session, name='new_session'),
    path('game/<int:pk>/heartbeat/', views.heartbeat, name='heartbeat'),
    path('game/<int:pk>/', views.page, {'tab': 'home'}, name='home'),
    path('game/<int:pk>/history/', views.page, {'tab': 'history'}, name='history'),
    path('game/<int:pk>/history.csv', views.open_history_csv, name='history_csv'),
    path('game/<int:pk>/settings/', views.page, {'tab': 'settings'}, name='settings'),
    path('game/<int:pk>/<str:tab>/change/', views.change, name='change'),
]
