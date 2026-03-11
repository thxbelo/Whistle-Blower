from django.db import models, transaction
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.utils import timezone

# Constants
DEPARTMENT_CHOICES = [
    ("Works", "Works"),
    ("Town Clerk's", "Town Clerk's"),
    ("Human Capital", "Human Capital"),
    ("Town Planning", "Town Planning"),
    ("Health Services", "Health Services"),
    ("Chamber Secretary", "Chamber Secretary"),
    ("Financial Services", "Financial Services"),
    ("Water and Sanitation", "Water and Sanitation"),
    ("Housing and Community", "Housing and Community"),
    ("Internal Audit and Risk Management", "Internal Audit and Risk Management"),
]

CRIME_CATEGORIES = [
    ("Corruption", "Corruption"),
    ("Fraud", "Fraud"),
    ("Theft", "Theft"),
    ("Abuse", "Abuse"),
    ("Other", "Other"),
]

# Custom Validators
def validate_not_future_date(value):
    if value > timezone.now().date():
        raise ValidationError("Date cannot be in the future.")

def validate_file_size(value):
    limit = 100 * 1024 * 1024  # 100MB
    if value.size > limit:
        raise ValidationError("File too large. Size should not exceed 100 MB.")

# Allowed MIME types mapped to their file extensions
ALLOWED_MIME_TYPES = {
    'application/pdf': ['pdf'],
    'application/msword': ['doc'],
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document': ['docx'],
    'application/vnd.ms-excel': ['xls'],
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': ['xlsx'],
    'image/jpeg': ['jpg', 'jpeg'],
    'image/png': ['png'],
    'audio/mpeg': ['mp3'],
    'video/mp4': ['mp4'],
    'application/zip': ['zip'],
    'application/x-zip-compressed': ['zip'],
}

def validate_file_type(value):
    """Validate file MIME type to prevent extension spoofing.

    Uses mimetypes (extension-based) as baseline. Unknown or disallowed types
    are rejected. Install 'filetype' (pip install filetype) for byte-level
    magic-number validation in production.
    """
    import mimetypes
    mime_type, _ = mimetypes.guess_type(value.name)

    # Try byte-level detection if filetype library is available
    try:
        import filetype as ft
        header = value.read(261)   # filetype only needs first 261 bytes
        value.seek(0)
        kind = ft.guess(header)
        if kind is not None:
            mime_type = kind.mime  # override extension-based guess with real magic
    except ImportError:
        pass  # filetype not installed; fall back to extension-based detection

    # Reject if MIME type cannot be determined OR is not in the allow-list
    if not mime_type or mime_type not in ALLOWED_MIME_TYPES:
        raise ValidationError(
            f"File type '{mime_type or 'unknown'}' is not allowed. "
            "Accepted types: PDF, DOC, DOCX, XLS, XLSX, JPG, PNG, MP3, MP4, ZIP."
        )

class User(AbstractUser):
    ROLE_CHOICES = [
        ('Auditor', 'Auditor'),
        ('Senior Auditor', 'Senior Auditor'),
        ('Director', 'Director'),
        ('Admin', 'System Administrator')
    ]
    
    role = models.CharField(max_length=50, choices=ROLE_CHOICES)
    srnumber = models.CharField(
        max_length=20,
        unique=True,
        verbose_name="Staff Registration Number"
    )
    department = models.CharField(max_length=50, choices=DEPARTMENT_CHOICES, blank=True,
        null=True)
    dark_mode = models.BooleanField(default=False)

    class Meta:
        indexes = [
            models.Index(fields=['srnumber']),
            models.Index(fields=['role']),
            models.Index(fields=['department']),
        ]
        permissions = [
            ("handle_audit_reports", "Can process audit reports"),
            ("view_anonymous_reports", "Can view anonymous submissions"),
        ]

class ReportBase(models.Model):
    # Incident Details
    report_title = models.CharField(max_length=200, verbose_name="Nature of Allegation")
    what_happened = models.TextField(verbose_name="Detailed Description")
    where_committed = models.CharField(max_length=100, verbose_name="Incident Location")
    who_involved = models.TextField(verbose_name="Persons Involved")
    when_committed = models.DateField(
        verbose_name="Date of Incident",
        validators=[validate_not_future_date]
    )
    amount_involved = models.CharField(
        max_length=50,
        verbose_name="Financial Amount Involved",
        blank=True,  
        null=True
    )
    
    # Classification
    property_damaged = models.CharField(
        max_length=3,
        choices=[('yes', 'Yes'), ('no', 'No')],
        verbose_name="Property Damage"
    )
    responsible_dept = models.CharField(
        max_length=50,
        choices=DEPARTMENT_CHOICES,
        verbose_name="Responsible Department"
    )
    crime_category = models.CharField(
        max_length=20,
        choices=CRIME_CATEGORIES,
        verbose_name="Category of Misconduct"
    )
    specify_other = models.CharField(
        max_length=200,
        blank=True,
        null=True,
        verbose_name="Specify Other Category"
    )

    # Evidence
    evidence = models.FileField(
        upload_to='evidence/%Y/%m/%d/',
        validators=[
            FileExtensionValidator([
                'pdf', 'doc', 'docx', 'xls', 'xlsx',
                'jpg', 'jpeg', 'png', 'mp3', 'mp4', 'zip'
            ]),
            validate_file_size,
            validate_file_type
        ],
        blank=True,
        null=True
    )

    class Meta:
        abstract = True

    def clean(self):
        if self.crime_category == 'Other' and not self.specify_other:
            raise ValidationError("Please specify the crime category when selecting 'Other'")

class AnonymousReport(ReportBase):
    # Optional Contact Info
    reporter_name = models.CharField(max_length=100, blank=True, null=True)
    reporter_email = models.EmailField(blank=True, null=True)
    reporter_phone = models.CharField(max_length=20, blank=True, null=True)

    # System Fields
    date_submitted = models.DateTimeField(auto_now_add=True)
    reference_number = models.CharField(max_length=20, unique=True, editable=False)
    is_verified = models.BooleanField(default=False)

    # Assignment and Audit Fields
    assigned_agent = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        limit_choices_to={'groups__name': 'Auditors'},
        related_name='assigned_anonymous_reports',
        verbose_name="Assigned Auditor"
    )
    assigned_at = models.DateTimeField(
        null=True, blank=True,
        verbose_name="Date Assigned"
    )

    PRIORITY_CHOICES = [
        ('high',   'High'),
        ('medium', 'Medium'),
        ('low',    'Low'),
    ]
    priority = models.CharField(
        max_length=10,
        choices=PRIORITY_CHOICES,
        default='medium',
        verbose_name="Investigation Priority"
    )
    investigation_deadline = models.DateField(
        null=True, blank=True,
        verbose_name="Investigation Deadline"
    )

    STATUS_CHOICES = [
        ('new', 'New Report'),
        ('investigating', 'Under Investigation'),
        ('pending', 'Pending Review'),
        ('resolved', 'Resolved'),
        ('referred', 'Referred to Authorities')
    ]
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='new',
        verbose_name="Report Status"
    )
    audit_notes = models.TextField(blank=True, null=True, verbose_name="Investigation Notes")
    feedback_notes = models.TextField(blank=True, null=True, verbose_name="Feedback Notes")
    feedback_status = models.CharField(
        max_length=20,
        choices=[('draft', 'Draft'), ('submitted', 'Submitted')],
        default='draft',
        verbose_name="Feedback Status"
    )
    last_updated = models.DateTimeField(auto_now=True, verbose_name="Last Updated")

    def save(self, *args, **kwargs):
        if not self.reference_number:
            with transaction.atomic():
                today = timezone.now().date()
                # select_for_update locks matching rows, preventing concurrent count duplication
                today_count = (
                    AnonymousReport.objects.select_for_update()
                    .filter(date_submitted__date=today)
                    .count() + 1
                )
                self.reference_number = f"WB-{today.strftime('%Y%m%d')}-{today_count:04d}"
        super().save(*args, **kwargs)

    class Meta:
        verbose_name = "Whistleblower Report"
        verbose_name_plural = "Whistleblower Reports"
        ordering = ['-date_submitted']
        indexes = [
            models.Index(fields=['reference_number']),
            models.Index(fields=['date_submitted']),
            models.Index(fields=['responsible_dept']),
            models.Index(fields=['crime_category']),
            models.Index(fields=['is_verified']),
            models.Index(fields=['reporter_name', 'reporter_email']),
            models.Index(fields=['assigned_agent']),
            models.Index(fields=['status']),
            models.Index(fields=['feedback_status']),
            # Composite indexes for common queries
            models.Index(fields=['-date_submitted', 'crime_category']),
            models.Index(fields=['-date_submitted', 'responsible_dept']),
            models.Index(fields=['crime_category', 'responsible_dept']),
            models.Index(fields=['assigned_agent', 'status']),
            models.Index(fields=['-last_updated', 'status']),
        ]

    def __str__(self):
        return f"{self.reference_number} - {self.report_title[:50]}"

    def get_status_display_custom(self):
        """Get human-readable status"""
        return dict(self.STATUS_CHOICES).get(self.status, self.status)

class AuditReport(ReportBase):
    
    originating_report = models.OneToOneField(
        AnonymousReport,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        verbose_name="Original Submission",
        unique=True  # Ensure one-to-one relationship
    )
    assigned_agent = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        limit_choices_to={'groups__name': 'Auditors'},
        related_name='assigned_audits'
    )
    assigned_to = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        limit_choices_to={'groups__name': 'Auditors'},
        related_name='assigned_reports',
        verbose_name="Assigned To"
    )
    audit_notes = models.TextField(blank=True, verbose_name="Investigation Notes")
    feedback_notes = models.TextField(blank=True, null=True, verbose_name="Feedback Notes")
    feedback_status = models.CharField(
        max_length=20,
        choices=[('draft', 'Draft'), ('submitted', 'Submitted')],
        default='draft',
        verbose_name="Feedback Status"
    )

    STATUS_CHOICES = [
        ('new', 'New Report'),
        ('investigating', 'Under Investigation'),
        ('resolved', 'Resolved'),
        ('pending', 'pending'),
        ('referred', 'Referred to Authorities')
    ]
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='new')
    resolution_details = models.TextField(blank=True, verbose_name="Resolution Summary")
    date_created = models.DateTimeField(auto_now_add=True)
    last_updated = models.DateTimeField(auto_now=True)
    case_number = models.CharField(max_length=20, unique=True, editable=False)

    def save(self, *args, **kwargs):
        if not self.case_number:
            with transaction.atomic():
                count = AuditReport.objects.select_for_update().count() + 1
                self.case_number = f"AUD-{timezone.now().strftime('%y%m')}-{count:03d}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.case_number} - {self.report_title[:50]}"

    class Meta:
        verbose_name = "Audit Case"
        verbose_name_plural = "Audit Cases"
        ordering = ['-date_created']
        indexes = [
            models.Index(fields=['case_number']),
            models.Index(fields=['date_created']),
            models.Index(fields=['status']),
            models.Index(fields=['assigned_agent']),
            models.Index(fields=['feedback_status']),
            models.Index(fields=['last_updated']),
            models.Index(fields=['status', 'assigned_agent']),
            models.Index(fields=['date_created', 'status']),
            # Additional composite indexes for performance
            models.Index(fields=['-date_created', 'assigned_agent', 'status']),
            models.Index(fields=['assigned_agent', '-date_created']),
            models.Index(fields=['feedback_status', 'status']),
        ]
        permissions = [
            ("close_audit_case", "Can mark cases as resolved"),
        ]

class FeedbackHistory(models.Model):
    """Model to store multiple feedback instances for reports"""
    report = models.ForeignKey(
        AnonymousReport,
        on_delete=models.CASCADE,
        related_name='feedback_history',
        verbose_name="Report",
        null=True,
        blank=True
    )
    # Legacy field for backward compatibility
    audit_report = models.ForeignKey(
        'AuditReport',
        on_delete=models.CASCADE,
        related_name='feedback_history_legacy',
        verbose_name="Audit Report (Legacy)",
        null=True,
        blank=True
    )
    auditor = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        verbose_name="Auditor"
    )
    feedback_notes = models.TextField(verbose_name="Feedback Notes")
    status = models.CharField(
        max_length=20,
        choices=[('draft', 'Draft'), ('submitted', 'Submitted')],
        default='draft',
        verbose_name="Status"
    )
    date_created = models.DateTimeField(auto_now_add=True)
    date_submitted = models.DateTimeField(null=True, blank=True, verbose_name="Submission Date")

    class Meta:
        verbose_name = "Feedback History"
        verbose_name_plural = "Feedback Histories"
        ordering = ['-date_created']
        indexes = [
            models.Index(fields=['report', 'status']),
            models.Index(fields=['auditor']),
            models.Index(fields=['date_created']),
        ]

    def __str__(self):
        report_id = self.report.reference_number if self.report else (self.audit_report.case_number if self.audit_report else 'Unknown')
        return f"Feedback by {self.auditor.username} for {report_id} on {self.date_created.strftime('%Y-%m-%d')}"


class AuditMessage(models.Model):
    """Model for messages between auditors and senior auditors regarding specific reports"""
    report = models.ForeignKey(
        AnonymousReport,
        on_delete=models.CASCADE,
        related_name='messages',
        verbose_name="Related Report",
        null=True,
        blank=True
    )
    # Legacy field for backward compatibility
    audit_report = models.ForeignKey(
        'AuditReport',
        on_delete=models.CASCADE,
        related_name='messages_legacy',
        verbose_name="Related Audit Report (Legacy)",
        null=True,
        blank=True
    )
    sender = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='sent_messages',
        verbose_name="Sender"
    )
    recipient = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='received_messages',
        verbose_name="Recipient"
    )
    message_text = models.TextField(verbose_name="Message")
    timestamp = models.DateTimeField(auto_now_add=True)
    is_read = models.BooleanField(default=False, verbose_name="Read Status")

    class Meta:
        verbose_name = "Audit Message"
        verbose_name_plural = "Audit Messages"
        ordering = ['timestamp']
        indexes = [
            models.Index(fields=['report', 'timestamp']),
            models.Index(fields=['sender']),
            models.Index(fields=['recipient', 'is_read']),
        ]

    def __str__(self):
        return f"Message from {self.sender.username} to {self.recipient.username} on {self.timestamp.strftime('%Y-%m-%d %H:%M')}"


class AuditLog(models.Model):
    ACTION_TYPES = (
        ('report_submitted', 'Report Submitted'),
        ('report_assigned', 'Report Assigned'),
        ('report_reassigned', 'Report Reassigned'),
        ('report_approved', 'Report Approved'),
        ('report_rejected', 'Report Rejected/Redo'),
        ('status_changed', 'Status Changed'),
        ('feedback_submitted', 'Feedback Submitted'),
        ('feedback_drafted', 'Feedback Drafted'),
        ('note_added', 'Note Added'),
        ('file_uploaded', 'File Uploaded'),
        ('message_sent', 'Message Sent'),
        ('user_login', 'User Login'),
        ('user_logout', 'User Logout'),
        ('user_created', 'User Created'),
        ('user_modified', 'User Modified'),
        ('user_deleted', 'User Deleted'),
        ('report_flagged', 'Report Flagged'),
        ('report_viewed', 'Report Viewed'),
        ('admin_action', 'Django Admin Action'),
        ('developer_only', 'Developer Action'),
    )
    
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    report = models.ForeignKey(AnonymousReport, on_delete=models.CASCADE, null=True, blank=True)
    audit_report = models.ForeignKey(AuditReport, on_delete=models.CASCADE, null=True, blank=True)
    action_type = models.CharField(max_length=40, choices=ACTION_TYPES)
    details = models.TextField()
    timestamp = models.DateTimeField(auto_now_add=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True, help_text="IP address of the user (admin only)")
    user_agent = models.TextField(null=True, blank=True, help_text="Browser and OS information (admin only)")
    
    def __str__(self):
        return f"{self.get_action_type_display()} by {self.user.username if self.user else 'System'} at {self.timestamp}"
    
    class Meta:
        verbose_name = "Audit Log"
        verbose_name_plural = "Audit Logs"
        ordering = ['-timestamp']
        indexes = [
            models.Index(fields=['timestamp']),
            models.Index(fields=['action_type']),
            models.Index(fields=['user']),
            models.Index(fields=['report']),
            models.Index(fields=['audit_report']),
            models.Index(fields=['action_type', 'timestamp']),
        ]


class ActiveSession(models.Model):
    """Track active sessions for real-time traffic monitoring"""
    SESSION_TYPES = [
        ('admin', 'Admin User'),
        ('whistleblower', 'Whistleblower'),
    ]

    session_key = models.CharField(max_length=40, unique=True)
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='active_sessions'
    )
    session_type = models.CharField(max_length=20, choices=SESSION_TYPES, default='whistleblower')
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True, default='')
    page_url = models.CharField(max_length=500, blank=True, default='')
    started_at = models.DateTimeField(auto_now_add=True)
    last_activity = models.DateTimeField(auto_now=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Active Session"
        verbose_name_plural = "Active Sessions"
        ordering = ['-last_activity']
        indexes = [
            models.Index(fields=['session_type', 'is_active']),
            models.Index(fields=['last_activity']),
            models.Index(fields=['is_active']),
        ]

    def __str__(self):
        user_str = self.user.username if self.user else 'Anonymous'
        return f"{self.session_type} - {user_str} ({self.ip_address})"


class APICallLog(models.Model):
    """Track every API/AJAX call with timing — feeds the God's Eye dashboard."""
    method = models.CharField(max_length=10)
    path = models.CharField(max_length=500)
    status_code = models.IntegerField(null=True, blank=True)
    response_time_ms = models.FloatField(null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True, default='')
    user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='api_calls'
    )
    timestamp = models.DateTimeField(auto_now_add=True)
    is_ajax = models.BooleanField(default=False)

    class Meta:
        verbose_name = "API Call Log"
        verbose_name_plural = "API Call Logs"
        ordering = ['-timestamp']
        indexes = [
            models.Index(fields=['timestamp']),
            models.Index(fields=['path']),
            models.Index(fields=['status_code']),
            models.Index(fields=['ip_address']),
            models.Index(fields=['timestamp', 'path']),
        ]

    def __str__(self):
        return f"{self.method} {self.path} → {self.status_code} ({self.response_time_ms}ms)"