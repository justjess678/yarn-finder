from django.urls import path, re_path
from . import views

urlpatterns = [
    path("", views.index, name="index"),
    path("search/", views.search, name="search"),
    re_path(r"^swatch/(?P<color>[0-9a-f]{6})\.png$", views.swatch, name="swatch"),
    re_path(r"^swatch/(?P<color>[0-9a-f]{6})-pin\.png$", views.swatch,
            {"shape": "pin"}, name="swatch_pin"),
    path("favourites/toggle/<int:yarn_id>/", views.toggle_favourite, name="toggle_favourite"),
    path("profile/", views.profile, name="profile"),
    path("privacy/", views.privacy, name="privacy"),
    path("how-it-works/", views.how_it_works, name="how_it_works"),
    path("how-to-pick-colours/", views.how_to_pick_colours, name="how_to_pick_colours"),
    path("about/", views.about, name="about"),
    path("brands/", views.brands, name="brands"),
    path("dye-lots/", views.dye_lots, name="dye_lots"),
    path("robots.txt", views.robots_txt),
]
