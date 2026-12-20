from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm

from accounts.models import RESERVED_HANDLES, User


class SignupForm(UserCreationForm):
    class Meta:
        model = User
        fields = ("username", "display_name")
        labels = {"username": "Handle", "display_name": "Display name (optional)"}
        help_texts = {
            "username": "3–30 lowercase letters, numbers, - or _. Public and permanent.",
            "display_name": "Shown next to your handle, e.g. “Ada Lovelace”.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].widget.attrs.update(
            {"autocomplete": "username", "autocapitalize": "none", "spellcheck": "false", "autofocus": True}
        )
        self.fields["display_name"].widget.attrs.update({"autocomplete": "name"})

    def clean_username(self):
        handle = (self.cleaned_data.get("username") or "").strip().lower()
        if handle in RESERVED_HANDLES:
            raise forms.ValidationError("That handle is reserved. Please choose another.")
        if User.objects.filter(username__iexact=handle).exists():
            raise forms.ValidationError("That handle is already taken.")
        return handle


class LoginForm(AuthenticationForm):
    error_messages = {
        "invalid_login": "That handle and password don’t match an account.",
        "inactive": "This account is inactive.",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = "Handle"
        self.fields["username"].widget.attrs.update({"autocapitalize": "none", "spellcheck": "false"})

    def clean_username(self):
        return (self.cleaned_data.get("username") or "").strip().lstrip("@").lower()


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ("display_name", "bio", "link")
        labels = {"display_name": "Display name", "bio": "Bio", "link": "Research link"}
        help_texts = {
            "bio": "A sentence or two about your research. Plain text.",
            "link": "Optional HTTPS link to your lab page, homepage or ORCID.",
        }
        widgets = {"bio": forms.Textarea(attrs={"rows": 4, "maxlength": 1000})}
