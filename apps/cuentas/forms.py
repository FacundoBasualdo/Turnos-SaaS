from django import forms
from django.contrib.auth.models import User


class AccountForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email"]

    def clean_username(self):
        username = (self.cleaned_data.get("username") or "").strip()
        if not username:
            raise forms.ValidationError("El usuario es obligatorio.")
        taken = User.objects.filter(username__iexact=username).exclude(pk=self.instance.pk)
        if taken.exists():
            raise forms.ValidationError("Ese usuario ya está en uso.")
        return username

    def clean_email(self):
        return (self.cleaned_data.get("email") or "").strip()
