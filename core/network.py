from django.conf import settings


def client_ip(request):
    """The visitor's address, for the login limit.

    Behind our own proxy, only the last forwarded entry is trustworthy: the proxy adds it,
    while a visitor can invent the ones before it.
    """
    if settings.TRUST_PROXY:
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[-1].strip()
        if forwarded:
            return forwarded
    return request.META.get("REMOTE_ADDR")
