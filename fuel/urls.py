from django.urls import path

from . import views

app_name = "fuel"

urlpatterns = [
    path("", views.planner_view, name="index"),
    path("api/route/", views.RouteView.as_view(), name="route"),
    path("api/health/", views.HealthView.as_view(), name="health"),
    path("map/", views.planner_view, name="map"),
]
