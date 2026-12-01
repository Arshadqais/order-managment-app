from django import forms
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin

from .forms import GmailField

User = get_user_model()


class StaffAccountCreationForm(forms.ModelForm):
    username = GmailField()

    class Meta:
        model = User
        fields = ("username",)

    def save(self, commit=True):
        user = super().save(commit=False)
        user.email = user.username
        user.set_unusable_password()
        if commit:
            user.save()
        return user


class StaffAccountAdmin(UserAdmin):
    add_form = StaffAccountCreationForm
    add_fieldsets = ((None, {"fields": ("username",)}),)


admin.site.unregister(User)
admin.site.register(User, StaffAccountAdmin)
