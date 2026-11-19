"""Présentation de la supervision, sans données médicales simulées."""
from datetime import timedelta
from math import ceil
import logging
from django.conf import settings
from django.db.models import Avg, Count, Q
from django.db.models.functions import TruncDate, TruncHour
from django.utils import timezone
from django.utils.module_loading import import_string

STATUSES = [('ACTIVE','#2b9f60'),('DRAFT','#efa000'),('EXPIRED','#8a96aa'),('REVOKED','#df494d')]
SCHEDULED_STATUS = ('SCHEDULED', '#306bc1')


def patient_consent_counts():
    from patients.models import Consent

    query = (
        Consent.objects.with_effective_status(timezone.localdate())
        .order_by().values('effective_status').annotate(count=Count('pk'))
    )
    counts = dict.fromkeys(Consent.Status.values, 0)
    counts.update({row['effective_status']: row['count'] for row in query})
    return counts

def consent_summary():
    provider = getattr(settings, 'CONSENTMED_CONSENT_SUMMARY', None)
    counts = None
    statuses = STATUSES.copy()
    if provider:
        try:
            result = import_string(provider)()
            scheduled = result.get(SCHEDULED_STATUS[0], 0)
            if type(scheduled) is not int or scheduled < 0:
                raise ValueError('Le compteur des consentements à venir est invalide.')
            if not all(type(result.get(status)) is int and result[status] >= 0 for status, _ in statuses):
                raise ValueError('Les compteurs doivent être des entiers positifs ou nuls.')
            if scheduled:
                statuses.append(SCHEDULED_STATUS)
            counts = result
        except Exception:
            logging.getLogger(__name__).exception('Statistiques de consentement indisponibles')
    total = sum(counts[s] for s,_ in statuses) if counts is not None else None
    offset, segments = 0, []
    for status,color in statuses:
        end = offset + (counts[status] / total * 100 if total else 0)
        if total: segments.append(f'{color} {offset:.4f}% {end:.4f}%')
        offset = end
    return {
        'consentements_actifs': counts['ACTIVE'] if counts is not None else None,
        'consentements_total': total,
        'consentements_connectes': counts is not None,
        'consentements_legende': [
            {'statut': 'À venir' if status == 'SCHEDULED' else status, 'couleur': color,
             'valeur': counts[status] if counts is not None else None}
            for status, color in statuses
        ],
        'anneau_fond': 'conic-gradient('+','.join(segments)+')' if total else '#e8edf4',
    }

def access_curve(logs, today=None):
    today = today or timezone.localdate()
    days = [today-timedelta(days=i) for i in range(29,-1,-1)]
    # Seules les connexions et les refus d'accès sont comptés, pas les modifications.
    query = logs.filter(type__in=['Connexion','Accès refusé'], cree_le__date__gte=days[0], cree_le__date__lte=today)
    counts = {r['day']:r['count'] for r in query.annotate(day=TruncDate('cree_le')).values('day').annotate(count=Count('pk'))}
    values = [counts.get(day,0) for day in days]
    step = max(1,ceil(max(values,default=0)/4))
    maximum = step*4
    points = [(42+i*548/29,180-value/maximum*152) for i,value in enumerate(values)]
    line = ' '.join(f'{x:.2f},{y:.2f}' for x,y in points)
    return {
        'courbe_points':line,'courbe_surface':'42,180 '+line+' 590,180',
        'courbe_grille':[{'y':180-i*38,'valeur':i*step} for i in range(5)],
        'courbe_dates':[{'x':f'{points[i][0]:.2f}','date':days[i]} for i in [0,7,14,21,29]],
        'courbe_jours':[{'date':d,'valeur':v} for d,v in zip(days,values)],
        'periode_debut':days[0],'periode_fin':today,
    }


def technical_activity_summary(now=None):
    from .models import EvenementTechnique

    now = now or timezone.now()
    period_start = now - timedelta(hours=24)
    events = EvenementTechnique.objects.filter(cree_le__gte=period_start, cree_le__lte=now)
    counts = events.aggregate(
        requests=Count('pk'),
        client_errors=Count(
            'pk',
            filter=Q(code_http__gte=400, code_http__lt=500),
        ),
        server_errors=Count('pk', filter=Q(code_http__gte=500)),
        slow_requests=Count('pk', filter=Q(duree_ms__gte=1000)),
        average_duration=Avg('duree_ms'),
    )

    current_hour = timezone.localtime(now).replace(minute=0, second=0, microsecond=0)
    hours = [current_hour - timedelta(hours=offset) for offset in range(23, -1, -1)]
    hourly_counts = {
        timezone.localtime(row['hour']).replace(minute=0, second=0, microsecond=0): row
        for row in events.annotate(hour=TruncHour('cree_le')).values('hour').annotate(
            requests=Count('pk'),
            server_errors=Count('pk', filter=Q(code_http__gte=500)),
        )
    }
    peak = max((hourly_counts.get(hour, {}).get('requests', 0) for hour in hours), default=0) or 1
    hourly_activity = []
    for index, hour in enumerate(hours):
        row = hourly_counts.get(hour, {})
        requests = row.get('requests', 0)
        errors = row.get('server_errors', 0)
        hourly_activity.append({
            'title': timezone.localtime(hour).strftime('%d/%m %Hh'),
            'label': hour.strftime('%Hh') if index % 4 == 0 or index == len(hours) - 1 else '',
            'requests': requests,
            'server_errors': errors,
            'request_height': round(requests * 100 / peak) if requests else 0,
            'error_height': round(errors * 100 / peak) if errors else 0,
        })

    return {
        'technical_requests': counts['requests'],
        'technical_client_errors': counts['client_errors'],
        'technical_server_errors': counts['server_errors'],
        'technical_slow_requests': counts['slow_requests'],
        'technical_average_ms': round(counts['average_duration'] or 0),
        'technical_start': period_start,
        'technical_end': now,
        'technical_hours': hourly_activity,
        'technical_recent_errors': events.filter(code_http__gte=400).order_by(
            '-cree_le', '-pk',
        )[:8],
    }
