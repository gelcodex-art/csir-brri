from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("setup/", views.first_admin, name="first_admin"),
    path("accidents/", views.accident_list, name="accident_list"),
    path("accidents/new/", views.accident_edit, name="accident_new"),
    path("accidents/<int:pk>/", views.accident_detail, name="accident_detail"),
    path("accidents/<int:pk>/edit/", views.accident_edit, name="accident_edit"),
    path("accidents/check/", views.accident_check, name="accident_check_new"),
    path("accidents/<int:pk>/check/", views.accident_check, name="accident_check"),
    path("accidents/<int:pk>/review/", views.accident_review, name="accident_review"),
    path("analysis/", views.analysis_page, name="analysis"),
    path("analysis/foreign-vehicles/", views.fatality_index_page, name="fatality_index"),
    path("export/<str:fmt>/", views.export, name="export"),
    path("import/", views.accident_import, name="accident_import"),
    path("import/chunk/", views.accident_import_chunk, name="accident_import_chunk"),
    path("station-codes/unknown/", views.station_codes_waiting, name="station_codes_waiting"),
    path("update-database/", views.update_database, name="update_database"),
    path("api/locations.json", views.locations_api, name="locations_api"),
    path("api/pins.json", views.pins_api, name="pins_api"),
    path("api/report-check.json", views.report_check_api, name="report_check_api"),
    path("api/geo/<str:name>.json", views.geo_api, name="geo_api"),
    # Removes the offline service worker from browsers that installed it earlier.
    path("sw.js", views.service_worker_removal, name="service_worker_removal"),
]
