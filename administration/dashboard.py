"""Présentation de la supervision, sans données médicales simulées."""
from datetime import timedelta
from math import ceil
import logging
from django.conf import settings
from django.db.models import Count
from django.db.models.functions import TruncDate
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
