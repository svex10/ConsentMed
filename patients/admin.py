from django.contrib import admin
from django.core.exceptions import ValidationError
from django.forms.models import BaseInlineFormSet

from .models import AccessRequest, AccessRequestCategory, ConsentProfessional


@admin.register(ConsentProfessional)
class ConsentProfessionalAdmin(admin.ModelAdmin):
    list_display = ("name", "specialty", "organization", "is_active", "is_demo")
    list_filter = ("is_active", "organization")
    search_fields = ("name", "specialty", "organization")

    @admin.display(boolean=True, description="Démonstration")
    def is_demo(self, professional):
        return bool(professional.demo_code)


class AccessRequestCategoryFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        if not any(
            form.cleaned_data.get("category") and not form.cleaned_data.get("DELETE")
            for form in self.forms
        ):
            raise ValidationError("Sélectionnez au moins une catégorie demandée.")


class AccessRequestCategoryInline(admin.TabularInline):
    model = AccessRequestCategory
    formset = AccessRequestCategoryFormSet
    extra = 1


@admin.register(AccessRequest)
class AccessRequestAdmin(admin.ModelAdmin):
    list_display = ("patient", "professional", "purpose", "status", "created_at")
    list_filter = ("status", "purpose")
    list_select_related = ("patient", "professional")
    readonly_fields = ("status", "created_at", "responded_at", "consent")
    inlines = (AccessRequestCategoryInline,)

    def has_change_permission(self, request, obj=None):
        return obj is None and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return False
