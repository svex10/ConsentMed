import logging
import time
from urllib.parse import urlsplit

from django.conf import settings
from django.db import DatabaseError

from .models import EvenementTechnique


logger = logging.getLogger(__name__)


class TechnicalActivityMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    @staticmethod
    def _is_static_request(path):
        for configured_url in (settings.STATIC_URL, getattr(settings, 'MEDIA_URL', '')):
            prefix = urlsplit(configured_url or '').path.strip('/')
            if prefix and path.startswith(f'/{prefix}/'):
                return True
        return False

    def __call__(self, request):
        if self._is_static_request(request.path_info):
            return self.get_response(request)

        started = time.perf_counter()
        status_code = 500
        try:
            response = self.get_response(request)
            status_code = response.status_code
            return response
        finally:
            match = request.resolver_match
            endpoint = (match.view_name if match and match.view_name else 'unresolved')[:150]
            try:
                EvenementTechnique.objects.create(
                    endpoint=endpoint,
                    methode=request.method[:10],
                    code_http=status_code,
                    duree_ms=max(0, int((time.perf_counter() - started) * 1000)),
                )
            except DatabaseError:
                logger.exception('Activité technique non enregistrée.')
