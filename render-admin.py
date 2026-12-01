"""Create the first administrator from one-time Render environment settings."""
import os

import django

django.setup()

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction

email = os.getenv("AFAD_INITIAL_ADMIN_EMAIL", "").strip().lower()
password = os.getenv("AFAD_INITIAL_ADMIN_PASSWORD", "")
if email and password:
    user_model = get_user_model()
    with transaction.atomic():
        if not user_model.objects.filter(is_superuser=True).exists():
            administrator = user_model.objects.select_for_update().filter(username__iexact=email).first()
            if administrator is None:
                administrator = user_model(username=email, email=email)
            try:
                validate_email(email)
                validate_password(password, administrator)
            except ValidationError as error:
                raise SystemExit("İlk yönetici bilgileri geçersiz: " + " ".join(error.messages))
            administrator.email = email
            administrator.is_active = True
            administrator.is_staff = True
            administrator.is_superuser = True
            administrator.set_password(password)
            administrator.save()
            print("İlk yönetici hesabı oluşturuldu. Tek kullanımlık kurulum ayarlarını kaldırabilirsiniz.")
