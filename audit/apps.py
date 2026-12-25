from django.apps import AppConfig


class AuditConfig(AppConfig):
    name = "audit"

    def ready(self):
        from django.contrib.auth.signals import user_logged_in

        from .models import AuditEvent, record

        def log_login(sender, request, user, **kwargs):
            record(user, AuditEvent.Action.LOGIN, user)

        user_logged_in.connect(log_login, dispatch_uid="audit_login", weak=False)
