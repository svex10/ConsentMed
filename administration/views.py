import csv
from datetime import date, datetime, time, timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.auth.views import LoginView, LogoutView
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, HttpResponse, HttpResponseBadRequest
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.decorators.http import require_POST
from .models import Etablissement, Justificatif, EvenementSecurite
from .forms import (
    ConsoleAuthenticationForm, CreationUtilisateurForm, ModificationUtilisateurForm,
    EtablissementForm, JustificatifForm, FiltreJournalForm, ProfessionnelAdminForm,
)
from .policy import BUSINESS, ROLES, console_required, has_patient_data, protected, role_of
from .services import audit, service_states
from patients.models import ConsentProfessional
from .services import assign_user_role

class ConnexionView(LoginView):
    template_name = 'administration/connexion.html'
    authentication_form = ConsoleAuthenticationForm
    next_page = reverse_lazy('administration:supervision')

class DeconnexionView(LogoutView):
    next_page = reverse_lazy('administration:connexion')

def page_context(request, query, per_page=10):
    page = Paginator(query, per_page).get_page(request.GET.get('page'))
    params = request.GET.copy()
    params.pop('page', None)
    return {'page_obj': page, 'querystring': params.urlencode(),
        'page_numbers': list(page.paginator.get_elided_page_range(page.number, on_each_side=1, on_ends=1))}


def _ensure_professional_profile(user):
    profile, created = ConsentProfessional.objects.get_or_create(
        user=user,
        defaults={
            'name': ' '.join(part for part in (user.first_name, user.last_name) if part)
            or user.get_username(),
            'verification_status': ConsentProfessional.VerificationStatus.PENDING,
            'is_active': False,
        },
    )
    if created or profile.verification_status != ConsentProfessional.VerificationStatus.APPROVED:
        profile.is_active = False
        profile.save(update_fields=('is_active',))
        if user.is_active:
            user.is_active = False
            user.save(update_fields=('is_active',))
    return profile


@console_required()
def supervision(request):
    now = timezone.now()
    logs = EvenementSecurite.objects.all()
    from .dashboard import access_curve, consent_summary, technical_activity_summary
    graphiques = {
        **access_curve(logs),
        **consent_summary(),
        **technical_activity_summary(),
    }
    return render(request, 'administration/supervision.html', {
        'utilisateurs_total': get_user_model().objects.count(),
        'etablissements_total': Etablissement.objects.count(),
        'refus_total': logs.filter(type='Accès refusé', cree_le__gte=now-timedelta(days=1)).count(),
        'alertes_total': logs.filter(gravite__in=['warning','critical'], cree_le__gte=now-timedelta(days=1)).count(),
        **graphiques, 'services': service_states(),
        'date_du_jour': timezone.localdate(),
    })

@console_required('manage_users')
def utilisateurs(request):
    query = get_user_model().objects.all().select_related(
        'professional_profile',
    ).prefetch_related('groups').order_by('username')
    q = request.GET.get('q','').strip()[:150]
    role = request.GET.get('role','')
    statut = request.GET.get('statut','')
    if q:
        query = query.filter(
            Q(username__icontains=q)
            | Q(first_name__icontains=q)
            | Q(last_name__icontains=q)
            | Q(email__icontains=q)
            | Q(professional_profile__name__icontains=q)
            | Q(professional_profile__profession__icontains=q)
            | Q(professional_profile__specialty__icontains=q)
            | Q(professional_profile__organization__icontains=q)
            | Q(professional_profile__registration_number__icontains=q)
        )
    if role in ROLES:
        query = query.filter(Q(groups__name=role) | Q(is_superuser=True) | Q(is_staff=True)) if role == 'Administrateur' else query.filter(groups__name=role, is_superuser=False, is_staff=False)
    if statut in ['actif','inactif']:
        query = query.filter(is_active=statut=='actif')
    verification = request.GET.get('verification', '')
    if verification not in ConsentProfessional.VerificationStatus.values:
        verification = ''
    if verification:
        query = query.filter(professional_profile__verification_status=verification)
    context = page_context(request, query.distinct())
    for user in context['page_obj']:
        user.role_label, user.protege = role_of(user), protected(user)
    context.update(
        q=q,
        role=role,
        statut=statut,
        roles=ROLES,
        verification=verification,
        verification_choices=ConsentProfessional.VerificationStatus.choices,
    )
    return render(request, 'administration/utilisateurs.html', context)

@console_required('manage_users')
def utilisateur_form(request, pk=None):
    user = get_object_or_404(get_user_model(), pk=pk) if pk else None
    if user and protected(user):
        raise PermissionDenied
    if user:
        initial = {'role': next((g.name for g in user.groups.all() if g.name in ROLES[:3]), 'Patient')}
        form = ModificationUtilisateurForm(request.POST or None, instance=user, initial=initial)
    else:
        form = CreationUtilisateurForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            account = form.save()
            assign_user_role(account, form.cleaned_data['role'])
            professional_profile = None
            if form.cleaned_data['role'] == 'Professionnel':
                professional_profile = _ensure_professional_profile(account)
            audit(request, 'Modification utilisateur' if user else 'Création utilisateur',
                f'Compte {account.username} ; rôle {form.cleaned_data["role"]}.')
        if (
            professional_profile
            and professional_profile.verification_status
            != ConsentProfessional.VerificationStatus.APPROVED
        ):
            messages.success(
                request,
                'Le compte a été enregistré. Le profil professionnel reste inactif jusqu’à sa validation.',
            )
        else:
            messages.success(request, 'Le compte a été enregistré.')
        return redirect('administration:utilisateurs')
    return render(request, 'administration/formulaire.html', {'form':form,
        'titre':'Modifier un utilisateur' if user else 'Ajouter un utilisateur', 'retour':'administration:utilisateurs',
        'description':'Les comptes administrateurs sont protégés. Aucun mot de passe n’est journalisé.'})


@console_required('manage_users')
def professionnel_detail(request, pk):
    profile = get_object_or_404(
        ConsentProfessional.objects.select_related('user'),
        user_id=pk,
    )
    if protected(profile.user):
        raise PermissionDenied

    action = request.POST.get('action', '') if request.method == 'POST' else ''
    form = ProfessionnelAdminForm(
        request.POST if action == 'save_profile' else None,
        instance=profile,
    )
    if request.method == 'POST':
        if action == 'save_profile':
            if form.is_valid():
                with transaction.atomic():
                    locked_profile = get_object_or_404(
                        ConsentProfessional.objects.select_for_update(of=('self',)).select_related('user'),
                        pk=profile.pk,
                    )
                    if protected(locked_profile.user):
                        raise PermissionDenied
                    for field in form.fields:
                        setattr(locked_profile, field, form.cleaned_data[field])
                    locked_profile.save(update_fields=tuple(form.fields))
                    audit(
                        request,
                        'Modification du profil professionnel',
                        f'Profil professionnel #{locked_profile.pk} modifié.',
                    )
                messages.success(request, 'Le profil professionnel a été enregistré.')
                return redirect('administration:professionnel_detail', pk=pk)
        else:
            transitions = {
                'approve': {
                    ConsentProfessional.VerificationStatus.PENDING:
                        ConsentProfessional.VerificationStatus.APPROVED,
                },
                'reject': {
                    ConsentProfessional.VerificationStatus.PENDING:
                        ConsentProfessional.VerificationStatus.REJECTED,
                    ConsentProfessional.VerificationStatus.APPROVED:
                        ConsentProfessional.VerificationStatus.REJECTED,
                },
                'reopen': {
                    ConsentProfessional.VerificationStatus.REJECTED:
                        ConsentProfessional.VerificationStatus.PENDING,
                },
            }
            if action not in transitions:
                return HttpResponseBadRequest('Action de vérification non reconnue.')
            motif = request.POST.get('motif', '').strip()[:500]
            if action == 'reject' and not motif:
                messages.error(request, 'Un motif est obligatoire pour refuser ou retirer une vérification.')
            else:
                with transaction.atomic():
                    locked_profile = get_object_or_404(
                        ConsentProfessional.objects.select_for_update(of=('self',)).select_related('user'),
                        pk=profile.pk,
                    )
                    if protected(locked_profile.user):
                        raise PermissionDenied
                    target = transitions[action].get(locked_profile.verification_status)
                    if target is None:
                        messages.error(request, 'Cette décision ne correspond plus au statut du profil.')
                    elif (
                        target == ConsentProfessional.VerificationStatus.APPROVED
                        and not locked_profile.user.groups.filter(name='Professionnel').exists()
                    ):
                        messages.error(
                            request,
                            'Attribuez d’abord le rôle Professionnel à ce compte.',
                        )
                    else:
                        locked_profile.verification_status = target
                        locked_profile.is_active = target == ConsentProfessional.VerificationStatus.APPROVED
                        locked_profile.save(update_fields=('verification_status', 'is_active'))
                        if locked_profile.user_id:
                            locked_profile.user.is_active = locked_profile.is_active
                            locked_profile.user.save(update_fields=('is_active',))
                        event_type = {
                            'approve': 'Validation du professionnel',
                            'reject': 'Refus du professionnel',
                            'reopen': 'Réexamen du professionnel',
                        }[action]
                        detail = (
                            f'{locked_profile.name} : {locked_profile.get_verification_status_display()}.'
                        )
                        if motif:
                            detail = f'{detail} Motif : {motif}'
                        audit(
                            request,
                            event_type,
                            detail,
                            'warning' if action == 'reject' else 'info',
                        )
                        messages.success(request, 'Le statut de vérification a été mis à jour.')
                        return redirect('administration:professionnel_detail', pk=pk)

    return render(request, 'administration/professionnel_detail.html', {
        'form': form,
        'profile': profile,
        'account': profile.user,
        'motif': request.POST.get('motif', '') if request.method == 'POST' else '',
    })


@console_required('manage_users')
@require_POST
def changer_statut_utilisateur(request, pk):
    with transaction.atomic():
        user = get_object_or_404(get_user_model().objects.select_for_update(), pk=pk)
        if protected(user) or user.pk == request.user.pk:
            raise PermissionDenied
        action = request.POST.get('action')
        if action not in ['activer','desactiver']:
            return HttpResponseBadRequest('Action non reconnue.')
        professional = ConsentProfessional.objects.filter(user=user).first()
        if action == 'activer' and professional and professional.verification_status != ConsentProfessional.VerificationStatus.APPROVED:
            messages.error(request, 'Vérifiez le profil professionnel avant d’activer ce compte.')
            return redirect('administration:utilisateurs')
        user.is_active = action == 'activer'
        user.save(update_fields=['is_active'])
        if professional:
            professional.is_active = user.is_active
            professional.save(update_fields=['is_active'])
        audit(request, 'Statut utilisateur', f'Compte {user.username} : {action}.')
    messages.success(request, 'Le statut du compte a été mis à jour.')
    return redirect('administration:utilisateurs')

@console_required('manage_users')
def supprimer_utilisateur(request, pk):
    user = get_object_or_404(get_user_model(), pk=pk)
    if protected(user) or user.pk == request.user.pk:
        raise PermissionDenied
    if request.method == 'POST':
        if request.POST.get('confirmation','') != user.username:
            messages.error(request, 'Recopiez exactement le nom d’utilisateur pour confirmer.')
        else:
            with transaction.atomic():
                user = get_object_or_404(get_user_model().objects.select_for_update(), pk=pk)
                if protected(user):
                    raise PermissionDenied
                if has_patient_data(user):
                    messages.error(request, 'Ce compte contient des données patient. Désactivez-le pour conserver son dossier.')
                    return redirect('administration:utilisateurs')
                audit(request, 'Suppression utilisateur', f'Suppression du compte {user.username} (id {user.pk}).', 'warning')
                user.delete()
            messages.success(request, 'Compte supprimé. Les événements d’audit sont conservés.')
            return redirect('administration:utilisateurs')
    return render(request, 'administration/suppression.html', {'compte':user})

@console_required('manage_roles')
def roles(request):
    groups = {g.name:g for g in Group.objects.filter(name__in=ROLES).prefetch_related('permissions')}
    if len(groups) != 4:
        messages.error(request, 'Initialisez les rôles avec : python manage.py initialiser_administration')
    permissions = {p.codename:p for p in Permission.objects.filter(content_type__app_label='administration', content_type__model='habilitation')}
    if request.method == 'POST' and len(groups) == 4:
        allowed_keys = {f'{i}_{code}' for code,label,allowed in BUSINESS for i,role in enumerate(ROLES) if role in allowed}
        submitted = set(request.POST.getlist('droits'))
        if not submitted.issubset(allowed_keys):
            return HttpResponseBadRequest('Une habilitation demandée dépasse les limites du rôle.')
        with transaction.atomic():
            for i,role in enumerate(ROLES):
                group = groups[role]
                for code,label,allowed in BUSINESS:
                    perm = permissions[code]
                    if f'{i}_{code}' in submitted:
                        group.permissions.add(perm)
                    else:
                        group.permissions.remove(perm)
            audit(request, 'Modification des rôles', 'Matrice des permissions métier mise à jour.', 'warning')
        messages.success(request, 'Les permissions ont été enregistrées.')
        return redirect('administration:roles')
    rows = []
    for code,label,allowed in BUSINESS:
        cells = []
        for i,role in enumerate(ROLES):
            group = groups.get(role)
            checked = group and any(p.codename == code for p in group.permissions.all())
            cells.append({'key':f'{i}_{code}', 'checked':checked, 'enabled':role in allowed, 'role':role})
        rows.append({'label':label,'cells':cells})
    return render(request, 'administration/roles.html', {'roles':ROLES,'lignes':rows, 'administrative_labels':['Gérer les utilisateurs','Valider les établissements','Voir les journaux de sécurité']})

@console_required('validate_organizations')
def etablissements(request):
    query = Etablissement.objects.all()
    q, statut = request.GET.get('q','').strip()[:150], request.GET.get('statut','')
    if q:
        query = query.filter(Q(nom__icontains=q)|Q(ville__icontains=q)|Q(identifiant_legal__icontains=q))
    if statut in Etablissement.Statut.values:
        query = query.filter(statut=statut)
    context = page_context(request,query.prefetch_related('justificatifs'), per_page=5)
    visible = list(context['page_obj'])
    selected = next((org for org in visible if str(org.pk) == request.GET.get('selection')), visible[0] if visible else None)
    listing = request.GET.copy()
    for key in ['selection','decision']: listing.pop(key,None)
    tabs = []
    for value,label in [('', 'Tous'),('pending','En attente de validation'),('approved','Validés'),('suspended','Suspendus'),('rejected','Refusés')]:
        params = listing.copy()
        params.pop('page',None)
        params['statut'] = value
        tabs.append({'label':label,'query':params.urlencode(),'active':statut==value})
    decision = request.GET.get('decision','')
    if not selected or decision not in {'pending':['rejected'],'approved':['suspended']}.get(selected.statut,[]):
        decision = ''
    context.update(q=q,statut=statut,statuts=Etablissement.Statut.choices, selected_org=selected,
        statut_tabs=tabs,listing_query=listing.urlencode(),decision=decision)
    return render(request,'administration/etablissements.html',context)

@console_required('validate_organizations')
def etablissement_form(request):
    form = EtablissementForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            org = form.save()
            audit(request, 'Création établissement', f'Dossier {org.nom} créé en attente de validation.')
        messages.success(request, 'Établissement enregistré. Ajoutez ses justificatifs avant validation.')
        return redirect('administration:etablissement_detail',pk=org.pk)
    return render(request,'administration/formulaire.html',{'form':form,'titre':'Ajouter un établissement',
        'description':'Le dossier sera créé en attente de validation.','retour':'administration:etablissements'})

@console_required('validate_organizations')
def etablissement_detail(request, pk):
    org = get_object_or_404(Etablissement,pk=pk)
    form = JustificatifForm(request.POST or None,request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            doc = form.save(commit=False)
            doc.etablissement = org
            doc.save()
            audit(request,'Ajout justificatif',f'Document ajouté au dossier {org.nom}.')
        messages.success(request,'Justificatif ajouté.')
        return redirect('administration:etablissement_detail',pk=org.pk)
    return render(request,'administration/etablissement_detail.html',{'org':org,'form':form})

TRANSITIONS = {'pending':{'approved','rejected'},'approved':{'suspended'},'suspended':{'approved'},'rejected':{'pending'}}

@console_required('validate_organizations')
@require_POST
def etablissement_statut(request, pk):
    with transaction.atomic():
        org = get_object_or_404(Etablissement.objects.select_for_update(),pk=pk)
        target = request.POST.get('statut')
        motif = request.POST.get('motif','').strip()[:500]
        if target not in TRANSITIONS[org.statut]:
            return HttpResponseBadRequest('Transition de statut non autorisée.')
        if target in ['rejected','suspended'] and not motif:
            messages.error(request,'Un motif est obligatoire pour refuser ou suspendre un établissement.')
        elif target == 'approved' and not org.justificatifs.exists():
            messages.error(request,'Ajoutez et vérifiez au moins un justificatif avant validation.')
        else:
            org.statut,org.motif = target,motif
            org.save(update_fields=['statut','motif','modifie_le'])
            if org.compte_responsable_id:
                org.compte_responsable.is_active = target == 'approved'
                org.compte_responsable.save(update_fields=['is_active'])
            audit(request,'Statut établissement',f'{org.nom} : {org.get_statut_display()}. {motif}',
                'warning' if target in ['rejected','suspended'] else 'info')
            messages.success(request,'Le statut a été mis à jour.')
    if request.POST.get('retour_liste') == '1':
        from django.http import QueryDict
        from django.urls import reverse
        from urllib.parse import urlencode
        # Ne jamais rediriger vers une URL fournie par le navigateur.
        incoming = QueryDict(request.POST.get('filtres',''))
        params = {key:incoming[key] for key in ['q','statut','page'] if key in incoming}
        params['selection'] = pk
        return redirect(reverse('administration:etablissements') + '?' + urlencode(params))
    return redirect('administration:etablissement_detail',pk=pk)

@console_required('validate_organizations')
def document(request, pk):
    doc = get_object_or_404(Justificatif,pk=pk)
    audit(request,'Lecture justificatif',f'Document {doc.pk} de {doc.etablissement.nom} téléchargé.')
    response = FileResponse(doc.fichier.open('rb'),as_attachment=True,filename=f'justificatif-{doc.pk}.pdf',content_type='application/pdf')
    response['X-Content-Type-Options'] = 'nosniff'
    return response

def journal_day_start(day):
    start = datetime.combine(day, time.min)
    return timezone.make_aware(start) if settings.USE_TZ else start


def journal_query(request):
    form = FiltreJournalForm(request.GET)
    query = EvenementSecurite.objects.all()
    if form.is_valid():
        data = form.cleaned_data
        if data.get('q'):
            query = query.filter(Q(acteur_nom__icontains=data['q'])|Q(detail__icontains=data['q']))
        if data.get('gravite'):
            query = query.filter(gravite=data['gravite'])
        if data.get('type'):
            query = query.filter(type=data['type'])
        start, end = data['debut'], data['fin']
        if start and start != date.min:
            query = query.filter(cree_le__gte=journal_day_start(start))
        if end and end != date.max:
            query = query.filter(cree_le__lt=journal_day_start(end + timedelta(days=1)))
    else:
        query = query.none()
    return form,query

@console_required('view_security_logs')
def journaux(request):
    form,query = journal_query(request)
    context = page_context(request,query,per_page=5)
    tabs = []
    for value,label in [('', 'Tous'),('info','Info'),('warning','Avertissement'),('critical','Critique')]:
        params = request.GET.copy()
        params.pop('page',None)
        params['gravite'] = value
        tabs.append({'label':label,'query':params.urlencode(),'active':request.GET.get('gravite','')==value})
    context.update(
        form=form,
        gravite_tabs=tabs,
        types=EvenementSecurite.objects.values_list('type', flat=True).distinct().order_by('type'),
    )
    return render(request,'administration/journaux.html',context)

def csv_safe(value):
    text = str(value or '')
    return "'" + text if text.lstrip().startswith(('=','+','-','@','\t','\r','\n')) else text

@console_required('view_security_logs')
def export_journaux(request):
    form,query = journal_query(request)
    if not form.is_valid():
        return HttpResponseBadRequest('Filtres invalides.')
    # Le filtre de date fixe la borne avant de journaliser cet export.
    cutoff = timezone.now()
    query = query.filter(cree_le__lte=cutoff)
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="consentmed-journaux.csv"'
    response.write('\ufeff')
    writer = csv.writer(response,delimiter=';')
    writer.writerow(['Date','Gravité','Événement','Utilisateur','Adresse IP','Détail'])
    for event in query.iterator():
        writer.writerow([csv_safe(v) for v in [timezone.localtime(event.cree_le).isoformat(),event.get_gravite_display(),event.type,event.acteur_nom,event.adresse_ip,event.detail]])
    audit(request,'Export des journaux','Export CSV des événements filtrés.')
    return response
