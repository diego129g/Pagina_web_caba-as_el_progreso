from django.urls import path

from .api_views import DispositivoBajaView, DispositivoRegistroView

urlpatterns = [
    path('dispositivos/', DispositivoRegistroView.as_view()),
    path('dispositivos/baja/', DispositivoBajaView.as_view()),
]
