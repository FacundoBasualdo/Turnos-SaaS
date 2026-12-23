from django import forms

from .models import TenantBranding


class TenantBrandingForm(forms.ModelForm):
    class Meta:
        model = TenantBranding
        fields = [
            "logo",
            "favicon",
            "primary_color",
            "secondary_color",
            "accent_color",
            "font_family",
            "cover_image",
            "welcome_message",
            "instagram_url",
            "whatsapp_contact_number",
        ]
        widgets = {
            "primary_color": forms.TextInput(attrs={"type": "color"}),
            "secondary_color": forms.TextInput(attrs={"type": "color"}),
            "accent_color": forms.TextInput(attrs={"type": "color"}),
            "welcome_message": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, allow_visual=True, **kwargs):
        super().__init__(*args, **kwargs)
        if not allow_visual:
            for name in (
                "logo",
                "favicon",
                "primary_color",
                "secondary_color",
                "accent_color",
                "font_family",
                "cover_image",
            ):
                self.fields[name].disabled = True
