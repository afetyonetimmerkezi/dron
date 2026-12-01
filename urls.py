from django.contrib.auth import views as auth
from django.urls import path, reverse_lazy
from core import imports, views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("giris/", auth.LoginView.as_view(template_name="login.html"), name="login"),
    path("cikis/", auth.LogoutView.as_view(), name="logout"),
    path("kayit/", views.register, name="register"),
    path("parola/", auth.PasswordResetView.as_view(template_name="reset.html", email_template_name="reset_email.txt",
         subject_template_name="reset_subject.txt", success_url=reverse_lazy("password_reset_done")), name="password_reset"),
    path("parola/gonderildi/", auth.PasswordResetDoneView.as_view(template_name="reset_done.html"), name="password_reset_done"),
    path("parola/<uidb64>/<token>/", auth.PasswordResetConfirmView.as_view(template_name="reset_confirm.html"),
         name="password_reset_confirm"),
    path("parola/tamam/", auth.PasswordResetCompleteView.as_view(template_name="reset_complete.html"), name="password_reset_complete"),
    path("il/<str:code>/<str:section>/", views.province_detail, name="province"),
    path("il/<str:code>/<str:section>/yeni/", views.edit, name="create"),
    path("il/<str:code>/<str:section>/<int:pk>/", views.edit, name="edit"),
    path("yonetim/kullanicilar/", views.accounts, name="accounts"),
    path("yonetim/kullanicilar/<int:pk>/", views.accounts, name="account"),
    path("yonetim/birimler/", views.manage_units, name="units"),
    path("yonetim/yillar/", views.years, name="years"),
    path("yonetim/gecmis/", views.history, name="history"),
    path("yonetim/excel/", imports.upload, name="upload"),
]
