from io import BytesIO

from django import forms
from django.utils import timezone
from PIL import Image, ImageOps

from .models import PatientProfile


class PatientProfileForm(forms.ModelForm):
    last_name = forms.CharField(
        label="Nom", max_length=150, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "family-name"}),
    )
    first_name = forms.CharField(
        label="Prénom", max_length=150, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "given-name"}),
    )
    email = forms.EmailField(
        label="Email", max_length=254, required=False,
        widget=forms.EmailInput(attrs={"autocomplete": "email"}),
    )
    photo_upload = forms.FileField(
        label="Changer la photo",
        required=False,
        help_text="JPG, PNG ou WebP. 5 Mo maximum.",
        widget=forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
    )

    class Meta:
        model = PatientProfile
        fields = (
            "last_name", "first_name", "birth_date", "sex", "cin", "phone",
            "email", "blood_group", "address", "photo_upload",
        )
        widgets = {
            "birth_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "phone": forms.TextInput(attrs={"type": "tel", "autocomplete": "tel"}),
            "address": forms.TextInput(attrs={"autocomplete": "street-address"}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial.update(
            last_name=user.last_name, first_name=user.first_name, email=user.email,
        )
        self.fields["birth_date"].widget.attrs["max"] = timezone.localdate().isoformat()
        self.fields["sex"].choices = [("", "Non renseigné"), *PatientProfile.Sex.choices]
        self.fields["blood_group"].choices = [("", "Non renseigné"), *PatientProfile.BLOOD_GROUPS]

    def clean_birth_date(self):
        birth_date = self.cleaned_data["birth_date"]
        if birth_date and birth_date > timezone.localdate():
            raise forms.ValidationError("La date de naissance doit être passée ou être aujourd’hui.")
        return birth_date

    def clean_photo_upload(self):
        upload = self.cleaned_data["photo_upload"]
        if not upload:
            return None
        if upload.size > 5 * 1024 * 1024:
            raise forms.ValidationError("La photo doit peser au maximum 5 Mo.")

        try:
            with Image.open(upload, formats=("JPEG", "PNG", "WEBP")) as image:
                if image.width * image.height > 24_000_000:
                    raise forms.ValidationError("Choisissez une photo de 24 mégapixels ou moins.")
                oriented = ImageOps.exif_transpose(image).convert("RGBA")
                thumbnail = ImageOps.fit(oriented, (192, 192), Image.Resampling.LANCZOS)
                thumbnail.info.clear()
                with BytesIO() as buffer:
                    thumbnail.save(buffer, format="PNG")
                    return buffer.getvalue()
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
            raise forms.ValidationError("Choisissez une image JPG, PNG ou WebP valide.") from error
