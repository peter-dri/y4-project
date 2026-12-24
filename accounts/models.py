from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """Project user. Role and registration number are added in milestone 2.

    Defined before the first migration because Django cannot easily swap the
    user model later.
    """
