"""
Signals for comprehensive audit logging
Captures all major actions including Django admin actions
"""

from django.db.models.signals import post_save, pre_delete
from django.contrib.admin.models import LogEntry, ADDITION, CHANGE, DELETION
from django.dispatch import receiver
from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.core.cache import cache
from django.utils import timezone
from .models import User, AnonymousReport, AuditLog, FeedbackHistory
import logging

logger = logging.getLogger(__name__)


@receiver(user_logged_in)
def log_user_login(sender, request, user, **kwargs):
    """Log user login events"""
    try:
        AuditLog.objects.create(
            user=user,
            action_type='user_login',
            details=f"User {user.username} logged in from {request.META.get('REMOTE_ADDR', 'unknown IP')}"
        )
    except Exception as e:
        logger.error(f"Error logging user login: {str(e)}")


@receiver(user_logged_out)
def log_user_logout(sender, request, user, **kwargs):
    """Log user logout events"""
    try:
        if user:
            AuditLog.objects.create(
                user=user,
                action_type='user_logout',
                details=f"User {user.username} logged out"
            )
    except Exception as e:
        logger.error(f"Error logging user logout: {str(e)}")


@receiver(post_save, sender=AnonymousReport)
def log_anonymous_report_changes(sender, instance, created, **kwargs):
    """Log anonymous report creation and updates"""
    try:
        if created:
            AuditLog.objects.create(
                report=instance,
                action_type='report_submitted',
                details=f"New anonymous report submitted: {instance.reference_number} - {instance.report_title}"
            )
    except Exception as e:
        logger.error(f"Error logging anonymous report changes: {str(e)}")

    # Invalidate dashboard and analytics caches whenever a report changes so
    # the Director dashboard API and analytics page reflect the new state on
    # the very next poll (within 1 TTL window at most).
    cache.delete_many([
        'director:dashboard_api',
        'analytics:dashboard',
        'auditor_stats',
    ])


# AuditReport signal removed as we're using only AnonymousReport now
# Status changes are logged in the views directly


@receiver(post_save, sender=FeedbackHistory)
def log_feedback_submission(sender, instance, created, **kwargs):
    """Log feedback submissions"""
    try:
        if created and instance.report:
            action_type = 'feedback_drafted' if instance.status == 'draft' else 'feedback_submitted'
            AuditLog.objects.create(
                user=instance.auditor,
                report=instance.report,
                action_type=action_type,
                details=f"Feedback {instance.status} for report {instance.report.reference_number} by {instance.auditor.first_name} {instance.auditor.last_name}"
            )
    except Exception as e:
        logger.error(f"Error logging feedback submission: {str(e)}")


@receiver(post_save, sender=User)
def log_user_changes(sender, instance, created, **kwargs):
    """Log user creation and modifications"""
    try:
        if created:
            AuditLog.objects.create(
                user=instance,
                action_type='user_created',
                details=f"New user created: {instance.username} ({instance.first_name} {instance.last_name})"
            )
        else:
            # Skip logging if it's just a login timestamp update
            if not hasattr(instance, '_skip_audit_log'):
                AuditLog.objects.create(
                    user=instance,
                    action_type='user_modified',
                    details=f"User {instance.username} profile updated"
                )
    except Exception as e:
        logger.error(f"Error logging user changes: {str(e)}")


@receiver(pre_delete, sender=User)
def log_user_deletion(sender, instance, **kwargs):
    """Log user deletions"""
    try:
        AuditLog.objects.create(
            user=instance,
            action_type='user_deleted',
            details=f"User deleted: {instance.username} ({instance.first_name} {instance.last_name})"
        )
    except Exception as e:
        logger.error(f"Error logging user deletion: {str(e)}")


@receiver(post_save, sender=LogEntry)
def log_django_admin_actions(sender, instance, created, **kwargs):
    """
    Capture Django admin actions (LogEntry) and create comprehensive audit logs
    This logs all actions performed through the Django admin interface
    """
    if not created:
        return  # Only log when admin action is first created

    try:
        # Determine action type
        if instance.action_flag == ADDITION:
            action_desc = "created"
        elif instance.action_flag == CHANGE:
            action_desc = "modified"
        elif instance.action_flag == DELETION:
            action_desc = "deleted"
        else:
            action_desc = "performed action on"

        # Build detailed message
        model_name = instance.content_type.model if instance.content_type else "unknown model"
        object_repr = instance.object_repr or "unknown object"
        change_message = instance.get_change_message() if hasattr(instance, 'get_change_message') else instance.change_message

        details = (
            f"Django Admin: {instance.user.username} {action_desc} {model_name} '{object_repr}'. "
            f"Change: {change_message}"
        )

        # Create audit log entry
        AuditLog.objects.create(
            user=instance.user,
            action_type='admin_action',
            details=details[:500]  # Limit to 500 characters to fit in TextField
        )

        logger.info(f"Django admin action logged: {details}")

    except Exception as e:
        logger.error(f"Error logging Django admin action: {str(e)}")


def init_signals():
    """
    Initialize signals - call this from apps.py ready() method
    """
    logger.info("Audit logging signals initialized")
