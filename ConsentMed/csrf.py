import ipaddress
from urllib.parse import urlsplit

from django.middleware.csrf import CsrfViewMiddleware


class LocalFhirPublishCsrfViewMiddleware(CsrfViewMiddleware):
    def _origin_verified(self, request):
        if (
            request.META.get("HTTP_ORIGIN") == "null"
            and self._is_local_fhir_publish(request)
        ):
            return True
        return super()._origin_verified(request)

    @staticmethod
    def _is_local_fhir_publish(request):
        match = request.resolver_match
        if (
            match is None
            or match.view_name != "patients:fhir_publish"
            or request.is_secure()
        ):
            return False

        try:
            hostname = urlsplit(f"//{request.get_host()}").hostname
        except ValueError:
            return False
        if hostname == "localhost":
            return True
        try:
            return ipaddress.ip_address(hostname or "").is_loopback
        except ValueError:
            return False
