from django import forms
from django.core.exceptions import ValidationError
from .models import AnonymousReport, AuditReport

class AnonymousReportForm(forms.ModelForm):
    class Meta:
        model = AnonymousReport
        fields = [
            'report_title',
            'what_happened',
            'where_committed',
            'who_involved',
            'when_committed',
            'amount_involved',
            'property_damaged',
            'responsible_dept',
            'crime_category',
            'specify_other',
            'evidence',
            'reporter_name',
            'reporter_email',
            'reporter_phone'
        ]
        widgets = {
            'when_committed': forms.DateInput(attrs={'type': 'date'}),
            'what_happened': forms.Textarea(attrs={'rows': 4}),
            'who_involved': forms.Textarea(attrs={'rows': 3}),
            'amount_involved': forms.Textarea(attrs={'rows': 1}),
            'specify_other': forms.Textarea(attrs={'rows': 2}),
            'reporter_name': forms.TextInput(),
            'reporter_email': forms.EmailInput(),
            'reporter_phone': forms.TextInput(),
            # Make sure responsible_dept has a blank option
            'responsible_dept': forms.Select(attrs={'class': 'form-control'}),
        }
    
    def __init__(self, *args, **kwargs):
        super(AnonymousReportForm, self).__init__(*args, **kwargs)
        # Make these fields not required
        self.fields['responsible_dept'].required = False
        self.fields['amount_involved'].required = False
        
        # Add a blank option to the responsible_dept dropdown
        self.fields['responsible_dept'].empty_label = "Select department (optional)"
        
        # Update labels to indicate they're optional
        self.fields['responsible_dept'].label = "Responsible Department (Optional)"
        self.fields['amount_involved'].label = "Amount Involved (Optional)"

    def clean(self):
        cleaned_data = super().clean()
        crime_category = cleaned_data.get('crime_category')
        specify_other = cleaned_data.get('specify_other')

        if crime_category == "Other" and not specify_other:
            self.add_error('specify_other', "This field is required when 'Other' is selected.")
        
        return cleaned_data

class AssignAgentForm(forms.ModelForm):
    class Meta:
        model = AuditReport
        fields = ('assigned_to',)