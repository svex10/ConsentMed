import secrets
import smtplib
from datetime import timedelta
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.core.mail import BadHeaderError, send_mail
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe

from patients.fhir_export import build_export_for_patient, patient_fhir_id
from patients.models import (
    AccessLog,
    AccessRequest,
    Consent,
    ConsentProfessional,
    MedicalDocument,
    PatientProfile,
)

from .forms import (
    EchangeEtablissementForm,
    InvitationProfessionnelForm,
    ServiceEtablissementForm,
)
from .models import (
    EchangeEtablissement,
    Etablissement,
    ProfessionnelEtablissement,
    ServiceEtablissement,
)
from .services import audit, invitation_digest


def etablissement_requis(permission=None):
    def decorator(view):
        @wraps(view)
        @never_cache
        def guarded(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path(), reverse('login'))
            if not request.user.groups.filter(name='Établissement').exists():
                raise PermissionDenied
            etablissement = Etablissement.objects.filter(
                compte_responsable=request.user,
                statut=Etablissement.Statut.VALIDE,
            ).first()
            if etablissement is None:
                raise PermissionDenied
            if permission and not request.user.has_perm(f'administration.{permission}'):
                raise PermissionDenied
            request.etablissement = etablissement
            return view(request, *args, **kwargs)
        return guarded
    return decorator


def _membres_actifs(etablissement):
    return ProfessionnelEtablissement.objects.filter(
        etablissement=etablissement,
        statut=ProfessionnelEtablissement.Statut.ACTIF,
        professionnel__is_active=True,
        professionnel__verification_status=ConsentProfessional.VerificationStatus.APPROVED,
        professionnel__user__is_active=True,
    ).select_related('professionnel', 'professionnel__user', 'service')


@require_safe
@etablissement_requis()
def tableau_de_bord(request):
    etablissement = request.etablissement
    today = timezone.localdate()
    start = today - timedelta(days=29)
    active_members = _membres_actifs(etablissement)
    member_ids = active_members.values('professionnel_id')
    requests = AccessRequest.objects.filter(professional_id__in=member_ids)
    exchanges = EchangeEtablissement.objects.filter(
        Q(expediteur=etablissement) | Q(destinataire=etablissement),
    )
    monthly_exchanges = exchanges.filter(cree_le__date__gte=start)
    pending_count = requests.filter(status=AccessRequest.Status.PENDING).count()

    activity_chart = []
    for week_index in range(5):
        week_start = start + timedelta(days=week_index * 7)
        week_end = min(week_start + timedelta(days=6), today)
        activity_chart.append({
            'label': week_end.strftime('%d %b'),
            'requests': requests.filter(
                created_at__date__gte=week_start,
                created_at__date__lte=week_end,
            ).count(),
            'exchanges': monthly_exchanges.filter(
                cree_le__date__gte=week_start,
                cree_le__date__lte=week_end,
            ).count(),
        })
    max_activity = max(
        (max(item['requests'], item['exchanges']) for item in activity_chart),
        default=0,
    ) or 1
    for item in activity_chart:
        item['request_height'] = max(3, round(item['requests'] * 100 / max_activity)) if item['requests'] else 2
        item['exchange_height'] = max(3, round(item['exchanges'] * 100 / max_activity)) if item['exchanges'] else 2

    recent = []
    for access in AccessLog.objects.filter(
        professional_id__in=member_ids,
        result=AccessLog.Result.ALLOWED,
    ).select_related('professional').only(
        'accessed_at', 'professional_name', 'data_label', 'professional__name',
    )[:10]:
        recent.append({
            'date': access.accessed_at,
            'label': access.professional_name,
            'action': 'a consulté un dossier autorisé.',
            'detail': access.data_label,
            'kind': 'access',
        })
    for exchange in exchanges.select_related('expediteur', 'destinataire')[:10]:
        direction = 'envoyé à' if exchange.expediteur_id == etablissement.pk else 'reçu de'
        other = exchange.destinataire if direction == 'envoyé à' else exchange.expediteur
        recent.append({
            'date': exchange.cree_le,
            'label': other.nom,
            'action': 'a reçu un échange FHIR.' if direction == 'reçu de' else 'a envoyé un échange FHIR.',
            'detail': '',
            'kind': 'exchange',
        })
    for member in ProfessionnelEtablissement.objects.filter(
        etablissement=etablissement,
        statut=ProfessionnelEtablissement.Statut.ACTIF,
        accepte_le__isnull=False,
    ).select_related('service')[:10]:
        recent.append({
            'date': member.accepte_le,
            'label': member.nom,
            'action': f'a rejoint le service {member.service.nom}.' if member.service_id else 'a rejoint votre établissement.',
            'detail': '',
            'kind': 'professional',
        })
    recent.sort(key=lambda item: item['date'], reverse=True)

    return render(request, 'accounts/establishment_dashboard.html', {
        'organization': etablissement,
        'professional_count': active_members.count(),
        'service_count': ServiceEtablissement.objects.filter(etablissement=etablissement).count(),
        'pending_request_count': pending_count,
        'monthly_exchange_count': monthly_exchanges.filter(expediteur=etablissement).count(),
        'activity_chart': activity_chart,
        'activity_start': start,
        'activity_end': today,
        'recent_activity': recent[:8],
    })


@require_safe
@etablissement_requis('manage_care_teams')
def professionnels(request):
    etablissement = request.etablissement
    members = ProfessionnelEtablissement.objects.filter(
        etablissement=etablissement,
    ).select_related('professionnel', 'service')
    query = request.GET.get('q', '').strip()
    service_id = request.GET.get('service', '')
    status = request.GET.get('statut', '')
    if query:
        members = members.filter(
            Q(nom__icontains=query)
            | Q(email__icontains=query)
            | Q(specialite__icontains=query)
            | Q(professionnel__name__icontains=query)
        )
    if service_id.isdigit():
        members = members.filter(service_id=int(service_id))
    if status == 'pending':
        members = members.filter(
            statut=ProfessionnelEtablissement.Statut.ACTIF,
        ).filter(
            Q(professionnel__isnull=True)
            | Q(professionnel__is_active=False)
            | ~Q(professionnel__verification_status=ConsentProfessional.VerificationStatus.APPROVED)
            | Q(professionnel__user__is_active=False)
        )
    elif status in ProfessionnelEtablissement.Statut.values:
        members = members.filter(statut=status)

    paginator = Paginator(members, 10)
    member_page = paginator.get_page(request.GET.get('page'))
    return render(request, 'accounts/establishment_professionals.html', {
        'organization': etablissement,
        'member_page': member_page,
        'services': ServiceEtablissement.objects.filter(etablissement=etablissement),
        'invite_form': InvitationProfessionnelForm(etablissement=etablissement),
        'query': query,
        'service_filter': service_id,
        'status_filter': status,
        'status_choices': (
            ('pending', 'En attente de vérification'),
            *ProfessionnelEtablissement.Statut.choices,
        ),
    })


class InvitationDeliveryError(Exception):
    pass


@require_POST
@etablissement_requis('manage_care_teams')
def inviter_professionnel(request):
    etablissement = request.etablissement
    form = InvitationProfessionnelForm(request.POST, etablissement=etablissement)
    if not form.is_valid():
        members = ProfessionnelEtablissement.objects.filter(
            etablissement=etablissement,
        ).select_related('professionnel', 'service')
        return render(request, 'accounts/establishment_professionals.html', {
            'organization': etablissement,
            'member_page': Paginator(members, 10).get_page(request.GET.get('page')),
            'services': ServiceEtablissement.objects.filter(etablissement=etablissement),
            'invite_form': form,
            'status_choices': (('pending', 'En attente de vérification'), *ProfessionnelEtablissement.Statut.choices),
        }, status=400)

    data = form.cleaned_data
    token = secrets.token_urlsafe(32)
    expires = timezone.now() + timedelta(days=7)
    invitation_url = request.build_absolute_uri(reverse(
        'accept_establishment_invitation', kwargs={'token': token},
    ))
    existing = ProfessionnelEtablissement.objects.filter(
        etablissement=etablissement, email__iexact=data['email'],
    ).first()
    if existing and existing.statut != ProfessionnelEtablissement.Statut.RETIRE:
        messages.error(request, 'Une invitation ou un rattachement existe déjà pour cette adresse.')
        return redirect('etablissement:professionnels')

    try:
        with transaction.atomic():
            member = existing or ProfessionnelEtablissement(etablissement=etablissement)
            member.professionnel = None
            member.service = data['service']
            member.nom = data['nom']
            member.email = data['email']
            member.specialite = data['specialite']
            member.statut = ProfessionnelEtablissement.Statut.INVITE
            member.invitation_hash = invitation_digest(token)
            member.invitation_expire_le = expires
            member.accepte_le = None
            member.save()
    except IntegrityError:
        messages.error(request, 'Une invitation ou un rattachement existe déjà pour cette adresse.')
        return redirect('etablissement:professionnels')

    try:
        sent = send_mail(
            f'Invitation à rejoindre {etablissement.nom} sur ConsentMed',
            (
                f'Bonjour {data["nom"]},\n\n'
                f'{etablissement.nom} vous invite à rejoindre le service {data["service"].nom} '
                f'sur ConsentMed.\n\n'
                f'Acceptez votre invitation avant le {timezone.localtime(expires):%d/%m/%Y} :\n'
                f'{invitation_url}\n\n'
                'Vous devrez créer ou utiliser un compte professionnel. '
                'Votre rattachement ne sera actif qu’après vérification de votre compte.'
            ),
            settings.DEFAULT_FROM_EMAIL,
            [data['email']],
            fail_silently=False,
        )
        if sent != 1:
            raise InvitationDeliveryError
    except (OSError, smtplib.SMTPException, BadHeaderError, InvitationDeliveryError):
        ProfessionnelEtablissement.objects.filter(
            pk=member.pk,
            invitation_hash=invitation_digest(token),
            statut=ProfessionnelEtablissement.Statut.INVITE,
        ).update(
            statut=ProfessionnelEtablissement.Statut.RETIRE,
            invitation_hash=None,
            invitation_expire_le=None,
        )
        messages.error(
            request,
            'L’email d’invitation n’a pas pu être envoyé. Vérifiez la configuration de messagerie puis réessayez.',
        )
        return redirect('etablissement:professionnels')

    messages.success(request, f'Invitation envoyée à {data["email"]}. Elle expire dans 7 jours.')
    return redirect('etablissement:professionnels')


@require_POST
@etablissement_requis('manage_care_teams')
def action_membre(request, pk):
    member = get_object_or_404(
        ProfessionnelEtablissement.objects.filter(etablissement=request.etablissement),
        pk=pk,
    )
    action = request.POST.get('action')
    if action == 'suspendre' and member.statut == ProfessionnelEtablissement.Statut.ACTIF:
        member.statut = ProfessionnelEtablissement.Statut.SUSPENDU
    elif action == 'reactiver' and member.statut == ProfessionnelEtablissement.Statut.SUSPENDU:
        member.statut = ProfessionnelEtablissement.Statut.ACTIF
    elif action == 'retirer' and member.statut != ProfessionnelEtablissement.Statut.RETIRE:
        member.statut = ProfessionnelEtablissement.Statut.RETIRE
        member.invitation_hash = None
        member.invitation_expire_le = None
    else:
        messages.info(request, 'Cette action ne s’applique pas au statut actuel.')
        return redirect('etablissement:professionnels')
    member.save(update_fields=('statut', 'invitation_hash', 'invitation_expire_le'))
    messages.success(request, 'Le rattachement a été mis à jour.')
    return redirect('etablissement:professionnels')


@require_safe
@etablissement_requis('manage_care_teams')
def services(request):
    etablissement = request.etablissement
    form = ServiceEtablissementForm()
    service_rows = ServiceEtablissement.objects.filter(
        etablissement=etablissement,
    ).annotate(
        membre_count=Count(
            'professionnels',
            filter=~Q(professionnels__statut=ProfessionnelEtablissement.Statut.RETIRE),
        ),
    )
    selected_id = request.GET.get('service', '')
    selected_service = service_rows.filter(pk=selected_id).first() if selected_id.isdigit() else service_rows.first()
    members = ProfessionnelEtablissement.objects.none()
    if selected_service:
        members = ProfessionnelEtablissement.objects.filter(
            etablissement=etablissement,
            service=selected_service,
        ).exclude(
            statut=ProfessionnelEtablissement.Statut.RETIRE,
        ).select_related('professionnel', 'service')
    return render(request, 'accounts/establishment_services.html', {
        'organization': etablissement,
        'services': service_rows,
        'selected_service': selected_service,
        'service_members': members,
        'service_form': form,
    })


@require_POST
@etablissement_requis('manage_care_teams')
def creer_service(request):
    etablissement = request.etablissement
    form = ServiceEtablissementForm(request.POST)
    if form.is_valid():
        service = form.save(commit=False)
        service.etablissement = etablissement
        try:
            with transaction.atomic():
                service.save()
        except IntegrityError:
            form.add_error('nom', 'Un service portant ce nom existe déjà.')
        else:
            messages.success(request, 'Le service a été créé.')
            return redirect('etablissement:services')
    return render(request, 'accounts/establishment_services.html', {
        'organization': etablissement,
        'services': ServiceEtablissement.objects.filter(
            etablissement=etablissement,
        ).annotate(membre_count=Count(
            'professionnels',
            filter=~Q(professionnels__statut=ProfessionnelEtablissement.Statut.RETIRE),
        )),
        'selected_service': None,
        'service_members': ProfessionnelEtablissement.objects.none(),
        'service_form': form,
    }, status=400)


@require_POST
@etablissement_requis('manage_care_teams')
def supprimer_service(request, pk):
    service = get_object_or_404(
        ServiceEtablissement.objects.filter(etablissement=request.etablissement),
        pk=pk,
    )
    if service.professionnels.exclude(
        statut=ProfessionnelEtablissement.Statut.RETIRE,
    ).exists():
        messages.error(request, 'Ce service ne peut pas être supprimé tant que des professionnels y sont rattachés.')
    else:
        service.delete()
        messages.success(request, 'Le service a été supprimé.')
    return redirect('etablissement:services')


@require_safe
@etablissement_requis('manage_care_teams')
def demandes_acces(request):
    etablissement = request.etablissement
    requests = AccessRequest.objects.filter(
        professional__etablissements__etablissement=etablissement,
        professional__etablissements__professionnel__isnull=False,
    ).select_related('professional', 'patient').prefetch_related('categories').distinct()
    pending_count = requests.filter(status=AccessRequest.Status.PENDING).count()
    status = request.GET.get('statut', '')
    service_id = request.GET.get('service', '')
    query = request.GET.get('q', '').strip()
    if status in AccessRequest.Status.values:
        requests = requests.filter(status=status)
    if service_id.isdigit():
        requests = requests.filter(professional__etablissements__service_id=int(service_id))
    if query:
        if query.upper().startswith('PAT-') and query[4:].isdigit():
            requests = requests.filter(patient_id=int(query[4:]))
        elif query.startswith('#') and query[1:].isdigit():
            requests = requests.filter(pk=int(query[1:]))
        elif query.isdigit():
            requests = requests.filter(pk=int(query))
        else:
            requests = requests.filter(
                Q(professional__name__icontains=query)
                | Q(purpose__icontains=query)
                | Q(purpose__in=[
                    value for value, label in Consent.Purpose.choices
                    if query.lower() in label.lower()
                ])
            )

    for access_request in requests:
        access_request.category_labels = [
            MedicalDocument.Category(category.category).label
            for category in access_request.categories.all()
        ]
        access_request.patient_reference = patient_fhir_id(access_request.patient)
        access_request.service = access_request.professional.etablissements.filter(
            etablissement=etablissement,
        ).values_list('service__nom', flat=True).first()
    page = Paginator(requests, 12).get_page(request.GET.get('page'))
    return render(request, 'accounts/establishment_requests.html', {
        'organization': etablissement,
        'request_page': page,
        'services': ServiceEtablissement.objects.filter(etablissement=etablissement),
        'status_choices': AccessRequest.Status.choices,
        'pending_count': pending_count,
        'status_filter': status,
        'service_filter': service_id,
        'query': query,
    })


def _exchange_consent_is_current(exchange, today):
    categories = [
        item.category for item in exchange.consentement.categories.all()
    ]
    active = Consent.objects.filter(
        pk=exchange.consentement_id,
        patient=exchange.patient,
        professional=exchange.professionnel,
        status=Consent.Status.ACTIVE,
        starts_on__lte=today,
        ends_on__gte=today,
    ).with_effective_status(today).filter(
        effective_status=Consent.Status.ACTIVE,
    ).exists()
    fingerprint = exchange.consentement.calculate_integrity_hash(categories)
    return bool(
        active
        and exchange.empreinte_consentement
        and constant_time_compare(exchange.empreinte_consentement, fingerprint)
    )


@require_safe
@etablissement_requis('exchange_fhir')
def echanges(request):
    etablissement = request.etablissement
    direction = request.GET.get('direction', 'envoyes')
    direction = 'recus' if direction == 'recus' else 'envoyes'
    return render(request, 'accounts/establishment_exchanges.html', {
        **_exchange_listing_context(
            etablissement,
            direction,
            page_number=request.GET.get('page'),
        ),
    })


def _exchange_listing_context(
    etablissement, direction, *, exchange_form=None, consent_loaded=False, page_number=None,
):
    received = direction == 'recus'
    base = (
        EchangeEtablissement.objects.filter(destinataire=etablissement)
        if received
        else EchangeEtablissement.objects.filter(expediteur=etablissement)
    )
    paginator = Paginator(
        base.select_related('expediteur', 'destinataire', 'professionnel', 'consentement')
        .prefetch_related('consentement__categories'),
        12,
    )
    page = paginator.get_page(page_number)
    page_exchanges = list(page.object_list)
    today = timezone.localdate()
    active_consent_ids = set(
        Consent.objects.filter(pk__in=[item.consentement_id for item in page_exchanges])
        .with_effective_status(today)
        .filter(effective_status=Consent.Status.ACTIVE)
        .values_list('pk', flat=True)
    )
    for exchange in page_exchanges:
        categories = [item.category for item in exchange.consentement.categories.all()]
        fingerprint = exchange.consentement.calculate_integrity_hash(categories)
        exchange.consent_active = bool(
            exchange.consentement_id in active_consent_ids
            and exchange.empreinte_consentement
            and constant_time_compare(exchange.empreinte_consentement, fingerprint)
        )
    page.object_list = page_exchanges
    if exchange_form is None and not received:
        exchange_form = EchangeEtablissementForm(etablissement=etablissement)
    return {
        'organization': etablissement,
        'exchange_page': page,
        'direction': direction,
        'exchange_form': exchange_form,
        'consent_loaded': consent_loaded,
        'sent_count': EchangeEtablissement.objects.filter(expediteur=etablissement).count(),
        'received_count': EchangeEtablissement.objects.filter(destinataire=etablissement).count(),
    }


@require_safe
@etablissement_requis('exchange_fhir')
def nouvel_echange(request):
    return redirect('etablissement:exchanges')


@require_safe
@etablissement_requis('exchange_fhir')
def detail_echange(request, pk):
    exchange = get_object_or_404(
        EchangeEtablissement.objects.filter(
            Q(expediteur=request.etablissement) | Q(destinataire=request.etablissement),
        ).select_related(
            'expediteur', 'destinataire', 'professionnel', 'consentement', 'patient',
        ).prefetch_related('consentement__categories'),
        pk=pk,
    )
    if not _exchange_consent_is_current(exchange, timezone.localdate()):
        raise Http404
    return render(request, 'accounts/establishment_exchange_detail.html', {
        'organization': request.etablissement,
        'exchange': exchange,
        'patient_reference': patient_fhir_id(exchange.patient),
        'is_sender': exchange.expediteur_id == request.etablissement.pk,
    })


@require_POST
@etablissement_requis('exchange_fhir')
def creer_echange(request):
    etablissement = request.etablissement
    form = EchangeEtablissementForm(request.POST, etablissement=etablissement)
    if not form.is_valid():
        consent_loaded = form.fields['consentement'].queryset.exists()
        response = render(request, 'accounts/establishment_exchanges.html', {
            **_exchange_listing_context(
                etablissement,
                'envoyes',
                exchange_form=form,
                consent_loaded=consent_loaded,
            ),
        }, status=400)
        response['Referrer-Policy'] = 'no-referrer'
        response['Cache-Control'] = 'private, no-store'
        return response

    if 'load_consents' in request.POST:
        consent_loaded = form.fields['consentement'].queryset.exists()
        if not consent_loaded:
            form.add_error('consentement', 'Aucun consentement actif trouvé pour ce patient et ce professionnel.')
        response = render(request, 'accounts/establishment_exchanges.html', {
            **_exchange_listing_context(
                etablissement,
                'envoyes',
                exchange_form=form,
                consent_loaded=consent_loaded,
            ),
        })
        response['Referrer-Policy'] = 'no-referrer'
        response['Cache-Control'] = 'private, no-store'
        return response
    if form.cleaned_data['consentement'] is None:
        form.add_error('consentement', 'Chargez puis sélectionnez un consentement actif.')
        response = render(request, 'accounts/establishment_exchanges.html', {
            **_exchange_listing_context(
                etablissement,
                'envoyes',
                exchange_form=form,
                consent_loaded=True,
            ),
        }, status=400)
        response['Referrer-Policy'] = 'no-referrer'
        response['Cache-Control'] = 'private, no-store'
        return response

    professional_member = form.cleaned_data['professionnel']
    consent = form.cleaned_data['consentement']
    today = timezone.localdate()
    selected_resources = list(dict.fromkeys(
        ('Patient', 'Consent', *form.cleaned_data['ressources'])
    ))
    recipient = form.cleaned_data['destinataire']
    failure_message = None
    with transaction.atomic():
        patient_profile = PatientProfile.objects.select_for_update().filter(
            access_code=form.cleaned_data['patient_code'],
        ).select_related('user').first()
        locked_member = ProfessionnelEtablissement.objects.select_for_update().filter(
            pk=professional_member.pk,
            etablissement=etablissement,
            statut=ProfessionnelEtablissement.Statut.ACTIF,
        ).first()
        current_recipient = Etablissement.objects.select_for_update().filter(
            pk=recipient.pk,
            statut=Etablissement.Statut.VALIDE,
        ).exclude(pk=etablissement.pk).first()
        professional = locked_member.professionnel if locked_member else None
        current_consent = None
        if patient_profile and professional and locked_member.est_actif:
            current_consent = Consent.objects.select_for_update().filter(
                pk=consent.pk,
                patient=patient_profile.user,
                professional=professional,
                status=Consent.Status.ACTIVE,
                starts_on__lte=today,
                ends_on__gte=today,
            ).with_effective_status(today).filter(
                effective_status=Consent.Status.ACTIVE,
            ).first()

        if not patient_profile or not current_recipient or not current_consent:
            failure_message = 'Le consentement, le patient ou le rattachement professionnel n’est plus valide.'
        else:
            consent_categories = list(
                current_consent.categories.values_list('category', flat=True),
            )
            consent_fingerprint = current_consent.calculate_integrity_hash(consent_categories)
            if (
                current_consent.integrity_hash
                and not constant_time_compare(current_consent.integrity_hash, consent_fingerprint)
            ):
                failure_message = 'Le consentement a été modifié et doit être vérifié avant tout échange.'
            else:
                payload, resource_count = build_export_for_patient(
                    request, patient_profile.user, selected_resources, current_consent, today,
                )
                if not resource_count:
                    failure_message = 'Aucune ressource autorisée ne correspond à cette sélection.'
                else:
                    exchange = EchangeEtablissement.objects.create(
                        expediteur=etablissement,
                        destinataire=current_recipient,
                        patient=patient_profile.user,
                        professionnel=professional,
                        consentement=current_consent,
                        empreinte_consentement=consent_fingerprint,
                        cree_par=request.user,
                        ressources=selected_resources,
                        contenu_fhir=payload,
                    )
                    AccessLog.objects.create(
                        patient=patient_profile.user,
                        professional=professional,
                        professional_name=professional.name,
                        data_label=f'Échange FHIR vers {current_recipient.nom}',
                        consent=current_consent,
                        result=AccessLog.Result.ALLOWED,
                    )
                    audit(
                        request,
                        'Échange FHIR interne',
                        f'Échange #{exchange.pk} envoyé vers {current_recipient.nom}, '
                        f'selon le consentement #{current_consent.pk}.',
                    )
    if failure_message:
        messages.error(request, failure_message)
        return redirect('etablissement:new_exchange')
    messages.success(request, 'L’échange FHIR a été enregistré et rendu accessible à l’établissement destinataire.')
    return redirect('etablissement:exchanges')


@require_safe
@etablissement_requis('exchange_fhir')
def telecharger_echange(request, pk):
    exchange = get_object_or_404(
        EchangeEtablissement.objects.filter(
            Q(expediteur=request.etablissement) | Q(destinataire=request.etablissement),
        ).select_related('consentement').prefetch_related('consentement__categories'),
        pk=pk,
    )
    if not _exchange_consent_is_current(exchange, timezone.localdate()):
        raise Http404
    audit(
        request,
        'Téléchargement d’un échange FHIR',
        f'Échange #{exchange.pk} téléchargé depuis l’espace établissement.',
    )
    response = HttpResponse(
        exchange.contenu_fhir,
        content_type='application/fhir+json; charset=utf-8',
    )
    response['Content-Disposition'] = f'attachment; filename="consentmed-echange-{exchange.pk}.json"'
    response['X-Content-Type-Options'] = 'nosniff'
    response['Cache-Control'] = 'private, no-store'
    response['Referrer-Policy'] = 'no-referrer'
    response['X-Robots-Tag'] = 'noindex, nofollow'
    return response
