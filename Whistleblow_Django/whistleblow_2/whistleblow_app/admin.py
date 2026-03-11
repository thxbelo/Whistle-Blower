from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django import forms
from django.core.exceptions import ValidationError
from django.contrib import messages
from django.utils.crypto import get_random_string
from .models import User


# ==================== ADMIN SITE CUSTOMIZATION ====================
admin.site.site_header = "Whistle Blower Admin"
admin.site.site_title = "Whistle Blower Admin"
admin.site.index_title = "Administration Panel"


# ==================== USER ADMIN ====================
class CustomUserCreationForm(forms.ModelForm):
    password1 = forms.CharField(label='Password', widget=forms.PasswordInput)
    password2 = forms.CharField(label='Password confirmation', widget=forms.PasswordInput)
    srnumber = forms.CharField(
        required=True,
        label="Staff Registration Number",
        help_text="Enter staff ID (alphanumeric allowed)"
    )

    class Meta:
        model = User
        fields = ('username', 'srnumber', 'department', 'role')

    def clean_srnumber(self):
        srnumber = self.cleaned_data.get('srnumber')
        if User.objects.filter(srnumber=srnumber).exists():
            raise ValidationError("This staff number already exists")
        return srnumber

    def clean_password2(self):
        password1 = self.cleaned_data.get('password1')
        password2 = self.cleaned_data.get('password2')
        if password1 and password2 and password1 != password2:
            raise ValidationError("Passwords don't match")
        return password2

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password1"])
        if commit:
            user.save()
        return user


class CustomUserChangeForm(forms.ModelForm):
    """Form for changing user passwords from admin with confirmation."""
    new_password1 = forms.CharField(
        label='New Password',
        widget=forms.PasswordInput(attrs={'class': 'form-control'}),
        required=False,
        help_text="Leave blank to keep the current password."
    )
    new_password2 = forms.CharField(
        label='Confirm New Password',
        widget=forms.PasswordInput(attrs={'class': 'form-control'}),
        required=False
    )

    class Meta:
        model = User
        fields = []

    def clean(self):
        cleaned_data = super().clean()
        p1 = cleaned_data.get('new_password1')
        p2 = cleaned_data.get('new_password2')
        if p1 or p2:
            if p1 != p2:
                raise ValidationError("Passwords don't match.")
        return cleaned_data


class CustomUserAdmin(UserAdmin):
    add_form = CustomUserCreationForm
    list_display = ('username', 'email', 'srnumber', 'department', 'role', 'is_staff', 'is_active')
    list_filter = ('role', 'department', 'is_staff', 'is_active')
    search_fields = ('username', 'srnumber', 'email', 'first_name', 'last_name')
    ordering = ('username',)
    actions = ['reset_password']

    fieldsets = (
        (None, {'fields': ('username', 'password')}),
        ('Personal info', {'fields': ('first_name', 'last_name', 'email')}),
        ('Work info', {'fields': ('srnumber', 'department', 'role')}),
        ('Permissions', {
            'fields': ('is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions'),
        }),
        ('Important dates', {'fields': ('last_login', 'date_joined')}),
    )

    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': ('username', 'password1', 'password2', 'srnumber', 'department', 'role'),
        }),
    )

    @admin.action(description="Reset password to temporary password")
    def reset_password(self, request, queryset):
        """Reset selected users' passwords to a random temporary password."""
        reset_info = []
        for user in queryset:
            temp_password = get_random_string(length=10, allowed_chars='abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789')
            user.set_password(temp_password)
            user.save(update_fields=['password'])
            reset_info.append(f"{user.username}: {temp_password}")

        if len(reset_info) == 1:
            self.message_user(
                request,
                f"Password reset successful. Temporary password for {reset_info[0]}. "
                "Please share this securely and ask the user to change it.",
                messages.SUCCESS
            )
        else:
            details = " | ".join(reset_info)
            self.message_user(
                request,
                f"Passwords reset for {len(reset_info)} users: {details}. "
                "Please share these securely and ask users to change them.",
                messages.SUCCESS
            )


# ==================== REGISTER ONLY USER & GROUP ====================
# Only User is registered here. Groups are auto-registered by Django's auth app.
# All other models (reports, logs, messages, etc.) are hidden from admin.
admin.site.register(User, CustomUserAdmin)
