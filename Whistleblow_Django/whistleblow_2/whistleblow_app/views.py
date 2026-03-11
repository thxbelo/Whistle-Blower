from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.contrib.auth import authenticate, login as auth_login, logout as auth_logout
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.models import Group
from django.db.models import Count, Q, F, Sum, Prefetch, Subquery, OuterRef, Case, When, Value, IntegerField
from datetime import timedelta, datetime
from django.utils import timezone
from django.http import HttpResponseForbidden, JsonResponse
from django.db.models.functions import Coalesce, TruncMonth, TruncDay, TruncHour, ExtractHour
from .models import AnonymousReport, AuditReport, User, AuditLog, AuditMessage, FeedbackHistory, ActiveSession
from .forms import AnonymousReportForm, AssignAgentForm
from .middleware import IPLoggingMiddleware
import logging
import json
from functools import wraps
from django.views.decorators.http import require_http_methods
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.cache import never_cache
from django.core.cache import cache

logger = logging.getLogger(__name__)


def safe_json(data):
    """Serialize data to JSON safe for embedding in HTML <script> tags.
    Escapes characters that could break out of a script context."""
    return json.dumps(data).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')

# Helper functions for group checks
def is_senior_auditor(user):
    return user.groups.filter(name='Senior Auditors').exists()

def is_audit_agent(user):
    return user.groups.filter(name='Auditors').exists()

def is_director(user):
    return user.groups.filter(name='Directors').exists()

# Custom decorators for group-based access control
def senior_auditor_required(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access this page.', extra_tags='danger')
            return redirect('login')
        if request.user.role == 'Admin':
            messages.error(request, 'Admin users can only access Django admin panel.', extra_tags='danger')
            return redirect('/admin/')
        if not is_senior_auditor(request.user):
            messages.error(request, 'Unauthorized access - Senior Auditor privileges required.', extra_tags='danger')
            return redirect('login')
        return view_func(request, *args, **kwargs)
    return wrapper

def audit_agent_required(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access this page.', extra_tags='danger')
            return redirect('login')
        if request.user.role == 'Admin':
            messages.error(request, 'Admin users can only access Django admin panel.', extra_tags='danger')
            return redirect('/admin/')
        if not is_audit_agent(request.user):
            messages.error(request, 'Unauthorized access - Auditor privileges required.', extra_tags='danger')
            return redirect('login')
        return view_func(request, *args, **kwargs)
    return wrapper

def director_required(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access this page.', extra_tags='danger')
            return redirect('login')
        if request.user.role == 'Admin':
            return redirect('/admin/')
        if not is_director(request.user):
            messages.error(request, 'Unauthorized access - Director privileges required.', extra_tags='danger')
            return redirect('login')
        return view_func(request, *args, **kwargs)
    return wrapper

# Home view
def home(request):
    return render(request, 'user/home.html')

# Authentication views
@never_cache
def login(request):
    # Authenticated user lands on /login/ (e.g. browser back button) → log them out.
    if request.user.is_authenticated:
        logger.debug(f"Authenticated user {request.user.username} navigated to /login/ — logging out")
        AuditLog.objects.create(
            user=request.user,
            action_type='user_logout',
            details=f"Auto-logged out: {request.user.username} navigated back to the login page",
        )
        auth_logout(request)
        messages.info(request, 'You have been logged out. Please sign in again.', extra_tags='info')
        return redirect('login')

    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')
        logger.debug(f"Attempting login for {username}")

        # Get IP address and user agent using middleware helper
        middleware = IPLoggingMiddleware(lambda r: None)
        ip_address = middleware.get_client_ip(request)
        user_agent = request.META.get('HTTP_USER_AGENT', '')

        user = authenticate(request, username=username, password=password)

        if user is not None:
            if user.is_active:
                auth_login(request, user)
                logger.debug(f"User {username} authenticated successfully from IP {ip_address}")

                # Create audit log for successful login with IP address
                # Only log IP for admin/staff users (not whistleblowers)
                if user.is_staff or user.is_superuser or is_senior_auditor(user) or is_audit_agent(user):
                    AuditLog.objects.create(
                        user=user,
                        action_type='user_login',
                        details=f"User {username} logged in successfully",
                        ip_address=ip_address,
                        user_agent=user_agent
                    )
                else:
                    # For non-admin users (whistleblowers), don't log IP
                    AuditLog.objects.create(
                        user=user,
                        action_type='user_login',
                        details=f"User {username} logged in successfully"
                    )

                # Check role and redirect accordingly
                if user.role == 'Admin':
                    logger.debug("User is Admin - redirecting to Django admin")
                    return redirect('/admin/')
                elif is_director(user):
                    logger.debug("User is Director - redirecting to Director Dashboard")
                    return redirect('director_dashboard')
                elif is_senior_auditor(user):
                    logger.debug("User is Senior Auditor")
                    return redirect('admin_dash')
                elif is_audit_agent(user):
                    logger.debug("User is Auditor")
                    return redirect('assigned')
                else:
                    logger.debug("User has no valid group")
                    messages.error(request, 'Your account is not authorized to access any dashboard.', extra_tags='danger')
                    auth_logout(request)
                    return redirect('login')
            else:
                logger.debug("User account is inactive")
                messages.error(request, 'Your account is inactive.', extra_tags='danger')

                # Log failed login attempt for inactive account (with IP if user is admin)
                if user and (user.is_staff or user.is_superuser):
                    AuditLog.objects.create(
                        user=user,
                        action_type='user_login',
                        details=f"Failed login attempt for {username}: Account inactive",
                        ip_address=ip_address,
                        user_agent=user_agent
                    )
        else:
            logger.debug(f"Invalid credentials for username: {username} from IP {ip_address}")
            messages.error(request, 'Invalid username or password.', extra_tags='danger')

            # Log failed login attempt with IP address
            # Truncate username to 50 chars to prevent log injection
            safe_username = (username or '')[:50]
            AuditLog.objects.create(
                user=None,
                action_type='user_login',
                details=f"Failed login attempt for username: {safe_username}",
                ip_address=ip_address,
                user_agent=user_agent
            )

    return render(request, 'registration/login.html')

@login_required
@login_required
@require_http_methods(["POST"])
def activity_ping(request):
    """Called by the client-side inactivity timer to confirm the user is still active.
    Django's SESSION_SAVE_EVERY_REQUEST=True handles extending the server session."""
    return JsonResponse({'ok': True})


def logout(request):
    logger.debug(f"Logging out user {request.user.username}")

    # Get IP address and user agent
    middleware = IPLoggingMiddleware(lambda r: None)
    ip_address = middleware.get_client_ip(request)
    user_agent = request.META.get('HTTP_USER_AGENT', '')

    # Create audit log for logout with IP address (only for admin/staff users)
    if request.user.is_staff or request.user.is_superuser or is_senior_auditor(request.user) or is_audit_agent(request.user):
        AuditLog.objects.create(
            user=request.user,
            action_type='user_logout',
            details=f"User {request.user.username} logged out",
            ip_address=ip_address,
            user_agent=user_agent
        )
    else:
        # For non-admin users, don't log IP
        AuditLog.objects.create(
            user=request.user,
            action_type='user_logout',
            details=f"User {request.user.username} logged out"
        )

    auth_logout(request)
    messages.success(request, 'You have been successfully logged out.', extra_tags='success')
    return redirect('login')

# Helper function to get audit report for anonymous report
def get_audit_report_for_anonymous(report):
    """Get the audit report associated with an anonymous report"""
    try:
        # Use filter() to get a queryset, then get the first one
        audit_reports = AuditReport.objects.filter(originating_report=report)
        if audit_reports.exists():
            return audit_reports.first()
    except AuditReport.DoesNotExist:
        pass
    return None

# Optimized AdminDash view with database query improvements and AJAX support
@ensure_csrf_cookie
@login_required
@senior_auditor_required
def AdminDash(request):
    logger.debug(f"AdminDash accessed by {request.user.username}")
    
    # Handle POST actions (assignment of reports)
    if request.method == "POST":
        if 'assigned_to' in request.POST and 'report_id' in request.POST:
            report_id = request.POST.get('report_id')
            assigned_to_id = request.POST.get('assigned_to')

            try:
                # Get the anonymous report
                anon_report = AnonymousReport.objects.get(reference_number=report_id)

                # Get the assigned auditor
                assigned_to = User.objects.get(id=assigned_to_id, groups__name='Auditors')

                # Update the report with assignment information
                old_status = anon_report.status
                anon_report.assigned_agent = assigned_to
                anon_report.status = 'investigating'
                anon_report.assigned_at = timezone.now()

                # Priority & deadline from form
                priority = request.POST.get('priority', 'medium')
                anon_report.priority = priority
                deadline_months = request.POST.get('deadline_months', '')
                if deadline_months:
                    try:
                        months = int(deadline_months)
                        anon_report.investigation_deadline = (
                            timezone.now() + timedelta(days=months * 30)
                        ).date()
                    except (ValueError, TypeError):
                        pass

                anon_report.save()

                # Create audit log
                deadline_str = str(anon_report.investigation_deadline) if anon_report.investigation_deadline else 'not set'
                AuditLog.objects.create(
                    user=request.user,
                    report=anon_report,
                    action_type='report_assigned',
                    details=(
                        f"Report {anon_report.reference_number} assigned to "
                        f"{assigned_to.first_name} {assigned_to.last_name}. "
                        f"Priority: {priority}. Deadline: {deadline_str}. "
                        f"Status changed from '{old_status}' to 'investigating'."
                    )
                )

                messages.success(request, 'Report assigned successfully!', extra_tags='success')
                cache.delete('auditor_stats')  # invalidate so next load reflects new assignment

                # If AJAX request, return JSON response
                if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                    return JsonResponse({
                        'success': True,
                        'message': 'Report assigned successfully!',
                        'reference_number': anon_report.reference_number,
                        'status': anon_report.status,
                        'status_display': anon_report.get_status_display_custom(),
                        'assigned_auditor': f"{assigned_to.first_name} {assigned_to.last_name}",
                        'assigned_auditor_id': assigned_to.id
                    })

                return redirect('admin_dash')

            except AnonymousReport.DoesNotExist:
                messages.error(request, 'Report not found.', extra_tags='danger')
            except User.DoesNotExist:
                messages.error(request, 'Invalid auditor selected.', extra_tags='danger')
            except Exception as e:
                logger.error(f"Error assigning report: {str(e)}")
                messages.error(request, 'An error occurred while assigning the report.', extra_tags='danger')

    # -------------------- Filtering & Dashboard -------------------- #
    filter_type = request.GET.get('filter', None)
    from_date_str = request.GET.get('from', None)
    to_date_str = request.GET.get('to', None)
    search_query = request.GET.get('search', None)

    # Parse date parameters with error handling
    from_date = None
    to_date = None
    
    if from_date_str:
        try:
            from_date = datetime.strptime(from_date_str, '%Y-%m-%d').date()
        except (ValueError, TypeError):
            messages.error(request, 'Invalid from date format', extra_tags='danger')
    
    if to_date_str:
        try:
            to_date = datetime.strptime(to_date_str, '%Y-%m-%d').date()
        except (ValueError, TypeError):
            messages.error(request, 'Invalid to date format', extra_tags='danger')

    # Initialize context variables
    combined_reports = []
    auditors = []
    title_suffix = ""
    show_reports_table = True
    show_audit_logs = False
    show_auditors_list = False
    audit_logs = []

    # Calculate percentage change using optimized queries
    current_month = timezone.now().replace(day=1)
    previous_month = (current_month - timedelta(days=1)).replace(day=1)
    
    current_month_reports = AnonymousReport.objects.filter(
        date_submitted__year=current_month.year,
        date_submitted__month=current_month.month
    ).count()
    
    previous_month_reports = AnonymousReport.objects.filter(
        date_submitted__year=previous_month.year,
        date_submitted__month=previous_month.month
    ).count()
    
    if previous_month_reports > 0:
        percentage_change = ((current_month_reports - previous_month_reports) / previous_month_reports) * 100
    else:
        percentage_change = 100 if current_month_reports > 0 else 0

    # Apply filters based on filter_type
    if filter_type == 'unassigned':
        # Show unassigned reports (reports without an assigned auditor)
        unassigned_reports = AnonymousReport.objects.filter(assigned_agent__isnull=True)
        title_suffix = " - Unassigned Reports"

        # Get all unassigned reports with optimized query
        for report in unassigned_reports.order_by('-date_submitted'):
            combined_reports.append({
                'type': 'anonymous',  # Changed to 'anonymous' to show assign form
                'id': report.reference_number,
                'report': report,
                'date': report.date_submitted,
                'status': report.status,
                'status_display': report.get_status_display_custom(),
                'status_class': report.status,
                'is_anonymous': not bool(report.reporter_name or report.reporter_email or report.reporter_phone),
                'audit_report': None,
                'assigned_auditor': 'Unassigned',
                'assigned_auditor_id': None
            })

        total_reports = unassigned_reports.count()
        pending_reports = 0
        investigating_reports = 0
        resolved_reports = 0
        
    elif filter_type == 'anonymous':
        # Show anonymous reports (where no personal info was provided)
        anonymous_reports = AnonymousReport.objects.filter(
            Q(reporter_name__isnull=True) | Q(reporter_name=''),
            Q(reporter_email__isnull=True) | Q(reporter_email=''),
            Q(reporter_phone__isnull=True) | Q(reporter_phone='')
        ).select_related('assigned_agent')
        title_suffix = " - Anonymous Reports"

        # Get the reports and process them
        for report in anonymous_reports.order_by('-last_updated'):
            # Determine type based on assignment status
            report_type = 'anonymous' if not report.assigned_agent else 'audit'

            combined_reports.append({
                'type': report_type,
                'id': report.reference_number,
                'report': report,
                'date': report.date_submitted,
                'status': report.status,
                'status_display': report.get_status_display_custom(),
                'status_class': report.status,
                'is_anonymous': True,
                'audit_report': None,
                'assigned_auditor': f"{report.assigned_agent.first_name} {report.assigned_agent.last_name}" if report.assigned_agent else 'Unassigned',
                'assigned_auditor_id': report.assigned_agent.id if report.assigned_agent else None
            })

        total_reports = anonymous_reports.count()
        status_counts = anonymous_reports.aggregate(
            pending=Count('pk', filter=Q(status='pending')),
            investigating=Count('pk', filter=Q(status='investigating')),
            resolved=Count('pk', filter=Q(status='resolved'))
        )
        pending_reports = status_counts['pending'] or 0
        investigating_reports = status_counts['investigating'] or 0
        resolved_reports = status_counts['resolved'] or 0
        
    elif filter_type == 'known':
        # Show reports with known identity (where personal info was provided)
        known_reports = AnonymousReport.objects.filter(
            Q(reporter_name__isnull=False) & ~Q(reporter_name='') |
            Q(reporter_email__isnull=False) & ~Q(reporter_email='') |
            Q(reporter_phone__isnull=False) & ~Q(reporter_phone='')
        ).select_related('assigned_agent')
        title_suffix = " - Known Identity Reports"

        # Get the reports and process them
        for report in known_reports.order_by('-last_updated'):
            # Determine type based on assignment status
            report_type = 'anonymous' if not report.assigned_agent else 'audit'

            combined_reports.append({
                'type': report_type,
                'id': report.reference_number,
                'report': report,
                'date': report.date_submitted,
                'status': report.status,
                'status_display': report.get_status_display_custom(),
                'status_class': report.status,
                'is_anonymous': False,
                'audit_report': None,
                'assigned_auditor': f"{report.assigned_agent.first_name} {report.assigned_agent.last_name}" if report.assigned_agent else 'Unassigned',
                'assigned_auditor_id': report.assigned_agent.id if report.assigned_agent else None
            })

        total_reports = known_reports.count()
        status_counts = known_reports.aggregate(
            pending=Count('pk', filter=Q(status='pending')),
            investigating=Count('pk', filter=Q(status='investigating')),
            resolved=Count('pk', filter=Q(status='resolved'))
        )
        pending_reports = status_counts['pending'] or 0
        investigating_reports = status_counts['investigating'] or 0
        resolved_reports = status_counts['resolved'] or 0
        
    elif filter_type == 'audit_logs':
        # Show audit logs
        title_suffix = " - Audit Logs"
        show_reports_table = False
        show_audit_logs = True
        
        # Get all audit logs with optimized query
        audit_logs = AuditLog.objects.select_related(
            'user', 'report', 'audit_report'
        ).exclude(action_type='developer_only').order_by('-timestamp')
        
        # Apply date filtering if provided
        if from_date:
            audit_logs = audit_logs.filter(timestamp__date__gte=from_date)
        if to_date:
            audit_logs = audit_logs.filter(timestamp__date__lte=to_date)
        
        total_reports = 0
        pending_reports = 0
        investigating_reports = 0
        resolved_reports = 0
        
    elif filter_type == 'auditors':
        # Show auditors list
        title_suffix = " - List of Auditors"
        show_reports_table = False
        show_auditors_list = True

        # Get all auditors with their statistics using AnonymousReport
        auditors = User.objects.filter(groups__name='Auditors').annotate(
            total_assigned=Coalesce(
                Subquery(
                    AnonymousReport.objects.filter(
                        assigned_agent=OuterRef('pk')
                    ).values('assigned_agent').annotate(
                        count=Count('pk')
                    ).values('count')[:1]
                ),
                0
            ),
            investigating=Coalesce(
                Subquery(
                    AnonymousReport.objects.filter(
                        assigned_agent=OuterRef('pk'),
                        status='investigating'
                    ).values('assigned_agent').annotate(
                        count=Count('pk')
                    ).values('count')[:1]
                ),
                0
            ),
            pending=Coalesce(
                Subquery(
                    AnonymousReport.objects.filter(
                        assigned_agent=OuterRef('pk'),
                        status='pending'
                    ).values('assigned_agent').annotate(
                        count=Count('pk')
                    ).values('count')[:1]
                ),
                0
            ),
            resolved=Coalesce(
                Subquery(
                    AnonymousReport.objects.filter(
                        assigned_agent=OuterRef('pk'),
                        status='resolved'
                    ).values('assigned_agent').annotate(
                        count=Count('pk')
                    ).values('count')[:1]
                ),
                0
            )
        ).order_by('-total_assigned')
        
        total_reports = 0
        pending_reports = 0
        investigating_reports = 0
        resolved_reports = 0

    elif filter_type == 'resolved':
        # Show only resolved reports that have been APPROVED
        title_suffix = " - Resolved Reports"

        # Get reports with status='resolved' AND that have been approved
        # A report is considered approved if it has a report_approved audit log entry
        approved_report_ids = AuditLog.objects.filter(
            action_type='report_approved'
        ).values_list('report_id', flat=True).distinct()

        resolved_reports_qs = AnonymousReport.objects.filter(
            status='resolved',
            id__in=approved_report_ids
        ).select_related('assigned_agent')

        # Apply date filtering if provided
        if from_date:
            resolved_reports_qs = resolved_reports_qs.filter(date_submitted__date__gte=from_date)
        if to_date:
            resolved_reports_qs = resolved_reports_qs.filter(date_submitted__date__lte=to_date)

        # Process resolved reports
        for report in resolved_reports_qs.order_by('-last_updated'):
            has_contact_info = bool(report.reporter_name or report.reporter_email or report.reporter_phone)
            report_type = 'resolved'  # Special type for resolved reports

            combined_reports.append({
                'type': report_type,
                'id': report.reference_number,
                'report': report,
                'date': report.date_submitted,
                'status': report.status,
                'status_display': report.get_status_display_custom(),
                'status_class': report.status,
                'is_anonymous': not has_contact_info,
                'audit_report': None,
                'assigned_auditor': f"{report.assigned_agent.first_name} {report.assigned_agent.last_name}" if report.assigned_agent else 'Unassigned',
                'assigned_auditor_id': report.assigned_agent.id if report.assigned_agent else None,
                'feedback_submitted': report.feedback_status == 'submitted'
            })

        total_reports = resolved_reports_qs.count()
        pending_reports = 0
        investigating_reports = 0
        resolved_reports = total_reports

    else:
        # Default: show all reports EXCEPT resolved ones
        title_suffix = ""

        # Get all anonymous reports excluding resolved (now contains all information)
        reports_qs = AnonymousReport.objects.select_related('assigned_agent').exclude(status='resolved')

        # Apply search filter if provided
        if search_query:
            reports_qs = reports_qs.filter(
                Q(reference_number__icontains=search_query) |
                Q(report_title__icontains=search_query) |
                Q(responsible_dept__icontains=search_query) |
                Q(assigned_agent__username__icontains=search_query) |
                Q(assigned_agent__first_name__icontains=search_query) |
                Q(assigned_agent__last_name__icontains=search_query)
            )

        # Apply date filtering
        if from_date:
            reports_qs = reports_qs.filter(date_submitted__date__gte=from_date)
        if to_date:
            reports_qs = reports_qs.filter(date_submitted__date__lte=to_date)

        # Process all reports
        for report in reports_qs.order_by('-last_updated'):
            # Determine if report has contact info (not anonymous)
            has_contact_info = bool(report.reporter_name or report.reporter_email or report.reporter_phone)

            # Determine type based on assignment status
            report_type = 'anonymous' if not report.assigned_agent else 'audit'

            combined_reports.append({
                'type': report_type,
                'id': report.reference_number,
                'report': report,
                'date': report.date_submitted,
                'status': report.status,
                'status_display': report.get_status_display_custom(),
                'status_class': report.status,
                'is_anonymous': not has_contact_info,
                'audit_report': None,  # No longer using separate audit report
                'assigned_auditor': f"{report.assigned_agent.first_name} {report.assigned_agent.last_name}" if report.assigned_agent else 'Unassigned',
                'assigned_auditor_id': report.assigned_agent.id if report.assigned_agent else None,
                'feedback_submitted': report.feedback_status == 'submitted'
            })

        # Calculate statistics with optimized queries (excluding resolved reports)
        total_reports = AnonymousReport.objects.exclude(status='resolved').count()

        # Get counts in single query using aggregation (excluding resolved)
        status_counts = AnonymousReport.objects.exclude(status='resolved').aggregate(
            pending=Count('pk', filter=Q(status='pending')),
            investigating=Count('pk', filter=Q(status='investigating')),
            new=Count('pk', filter=Q(status='new'))
        )

        pending_reports = status_counts['pending'] or 0
        investigating_reports = status_counts['investigating'] or 0
        resolved_reports = 0  # Don't show resolved count in default view

    # If we're not in a special view, get auditor statistics
    if not show_auditors_list:
        # Single JOIN-based aggregation replaces 4 correlated subqueries.
        # Cached for 2 minutes so repeated page loads don't re-hit the DB.
        auditors = cache.get('auditor_stats')
        if auditors is None:
            auditors = list(
                User.objects.filter(groups__name='Auditors').annotate(
                    total_assigned=Count('assigned_anonymous_reports', distinct=True),
                    investigating=Count(
                        'assigned_anonymous_reports',
                        filter=Q(assigned_anonymous_reports__status='investigating')
                    ),
                    pending=Count(
                        'assigned_anonymous_reports',
                        filter=Q(assigned_anonymous_reports__status='pending')
                    ),
                    resolved=Count(
                        'assigned_anonymous_reports',
                        filter=Q(assigned_anonymous_reports__status='resolved')
                    ),
                ).order_by('-total_assigned')
            )
            cache.set('auditor_stats', auditors, 120)

    # Calculate resolution rate
    total_assigned_reports = AnonymousReport.objects.exclude(status='new').count()
    if total_assigned_reports > 0:
        resolution_rate = (resolved_reports / total_assigned_reports) * 100
    else:
        resolution_rate = 0

    # Create context for both AJAX and normal requests
    context = {
        'total_reports': total_reports,
        'pending_reports': pending_reports,
        'investigating_reports': investigating_reports,
        'resolved_reports': resolved_reports,
        'recent_reports': combined_reports,
        'auditors': auditors,
        'audit_logs': audit_logs if show_audit_logs else [],
        'current_user': request.user,
        'current_date': timezone.now().strftime("%B %d, %Y"),
        'current_filter': filter_type,
        'page_title': f"Reports Dashboard{title_suffix}",
        'show_reports_table': show_reports_table,
        'show_audit_logs': show_audit_logs,
        'show_auditors_list': show_auditors_list,
        'resolution_rate': round(resolution_rate, 2),
        'percentage_change': round(percentage_change, 1),
        'from_date': from_date_str,
        'to_date': to_date_str,
        'search_query': search_query,
    }
    
    # Check if it's an AJAX request
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        # Return only the dashboard content for AJAX requests
        return render(request, 'audit/dashboard_content.html', context)
    
    # Regular request - return full template
    return render(request, 'audit/AdminDash.html', context)

# AJAX endpoint for assigning reports
@require_http_methods(["POST"])
@login_required
@senior_auditor_required
def assign_report_ajax(request):
    """AJAX endpoint for assigning reports"""
    try:
        data = json.loads(request.body)
        report_id = data.get('report_id')
        auditor_id = data.get('auditor_id')

        # Get the anonymous report
        anon_report = AnonymousReport.objects.get(reference_number=report_id)

        # Get the assigned auditor
        assigned_to = User.objects.get(id=auditor_id, groups__name='Auditors')

        # Update the report with assignment information
        old_status = anon_report.status
        anon_report.assigned_agent = assigned_to
        anon_report.status = 'investigating'
        anon_report.assigned_at = timezone.now()

        priority = data.get('priority', 'medium')
        anon_report.priority = priority
        deadline_months = data.get('deadline_months', '')
        if deadline_months:
            try:
                months = int(deadline_months)
                anon_report.investigation_deadline = (
                    timezone.now() + timedelta(days=months * 30)
                ).date()
            except (ValueError, TypeError):
                pass

        anon_report.save()
        cache.delete('auditor_stats')  # invalidate so next load reflects new assignment

        # Create audit log
        deadline_str = str(anon_report.investigation_deadline) if anon_report.investigation_deadline else 'not set'
        AuditLog.objects.create(
            user=request.user,
            report=anon_report,
            action_type='report_assigned',
            details=(
                f"Report {anon_report.reference_number} assigned to "
                f"{assigned_to.first_name} {assigned_to.last_name}. "
                f"Priority: {priority}. Deadline: {deadline_str}. "
                f"Status changed from '{old_status}' to 'investigating'."
            )
        )

        return JsonResponse({
            'success': True,
            'message': 'Report assigned successfully!',
            'reference_number': anon_report.reference_number,
            'status': anon_report.status,
            'status_display': anon_report.get_status_display_custom(),
            'assigned_auditor': f"{assigned_to.first_name} {assigned_to.last_name}",
            'assigned_auditor_id': assigned_to.id,
            'priority': priority,
            'investigation_deadline': str(anon_report.investigation_deadline) if anon_report.investigation_deadline else '',
        })

    except AnonymousReport.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Report not found'}, status=404)
    except User.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Invalid auditor selected'}, status=400)
    except Exception as e:
        logger.error(f"Error assigning report via AJAX: {str(e)}")
        return JsonResponse({'success': False, 'error': 'An unexpected error occurred'}, status=500)

# Add new view for reassigning reports
@require_http_methods(["POST"])
@login_required
@senior_auditor_required
def reassign_report(request):
    """Reassign a report to a different auditor - requires comment"""
    try:
        data = json.loads(request.body)
        report_id = data.get('report_id')
        new_auditor_id = data.get('new_auditor_id')
        comment = data.get('comment', '').strip()

        # Validate that comment is provided
        if not comment:
            return JsonResponse({'error': 'Comment is required when reassigning a report', 'success': False}, status=400)

        # Get the report
        report = AnonymousReport.objects.get(reference_number=report_id)

        # Get the new auditor
        new_auditor = User.objects.get(id=new_auditor_id, groups__name='Auditors')

        # Store the old auditor for logging
        old_auditor = report.assigned_agent

        # Update the report
        report.assigned_agent = new_auditor
        report.status = 'investigating'  # Reset status to investigating
        report.save()

        # Create audit log with comment
        AuditLog.objects.create(
            user=request.user,
            report=report,
            action_type='report_reassigned',
            details=f"Report {report_id} reassigned from {old_auditor.first_name} {old_auditor.last_name} to {new_auditor.first_name} {new_auditor.last_name}. Comment: {comment}"
        )

        return JsonResponse({'success': True})

    except AnonymousReport.DoesNotExist:
        return JsonResponse({'error': 'Report not found'}, status=404)
    except User.DoesNotExist:
        return JsonResponse({'error': 'Invalid auditor selected'}, status=400)
    except Exception as e:
        return JsonResponse({'error': 'An unexpected error occurred'}, status=500)

# Add view for notifications
@login_required
def get_notifications(request):
    """Get notifications for the current user - role-aware"""
    try:
        # Per-user notification cache (20 s) — this endpoint is polled
        # frequently; short TTL keeps results fresh enough for real-time feel.
        notif_cache_key = f"notifications:{request.user.id}"
        cached = cache.get(notif_cache_key)
        if cached is not None:
            return JsonResponse({'notifications': cached})

        if is_senior_auditor(request.user):
            # Senior Auditor: sees global activity
            notifications = AuditLog.objects.select_related('user', 'report').filter(
                Q(action_type='user_created') |
                Q(action_type='user_modified') |
                Q(action_type='feedback_submitted') |
                Q(action_type='message_sent') |
                Q(action_type='report_submitted') |
                Q(action_type='report_assigned') |
                Q(action_type='report_reassigned')
            ).order_by('-timestamp')[:20]

        elif is_audit_agent(request.user):
            # Auditor: sees only notifications relevant to their assigned reports
            notifications = AuditLog.objects.select_related('user', 'report').filter(
                Q(action_type__in=[
                    'message_sent',
                    'report_assigned',
                    'report_reassigned',
                    'report_approved',
                    'report_rejected',
                ]),
                Q(report__assigned_agent=request.user),
                ~Q(user=request.user)
            ).order_by('-timestamp')[:20]

        else:
            return JsonResponse({'notifications': []})

        notification_data = []
        for notification in notifications:
            notification_data.append({
                'id': notification.id,
                'action_type': notification.action_type,
                'action_display': notification.get_action_type_display(),
                'details': notification.details,
                'timestamp': notification.timestamp.strftime('%Y-%m-%d %H:%M:%S'),
                'user': notification.user.username if notification.user else 'System',
                'report_id': notification.report.reference_number if notification.report else None
            })

        cache.set(notif_cache_key, notification_data, 20)
        return JsonResponse({'notifications': notification_data})

    except Exception as e:
        return JsonResponse({'error': 'An unexpected error occurred'}, status=500)

# Auditor views
@login_required
@audit_agent_required
def auditAgent(request):
    logger.debug(f"auditAgent accessed by {request.user.username}")
    reference_number = None
    submitted = False

    if request.method == 'POST':
        form = AnonymousReportForm(request.POST, request.FILES)
        if form.is_valid():
            report = form.save()
            reference_number = report.reference_number
            submitted = True

            # Create audit log for report submission
            AuditLog.objects.create(
                user=request.user,
                report=report,
                action_type='report_submitted',
                details=f"Report {report.reference_number} submitted by auditor {request.user.username}"
            )

            form = AnonymousReportForm()  # Reset form after successful save
            messages.success(request, 'Report submitted successfully!', extra_tags='success')
        else:
            messages.error(request, 'Please correct the errors below.', extra_tags='danger')
    else:
        form = AnonymousReportForm()

    return render(request, 'audit/auditAgent.html', {
        'form': form,
        'reference_number': reference_number,
        'submitted': submitted
    })

@ensure_csrf_cookie
@login_required
@audit_agent_required
def assigned(request):
    logger.debug(f"assigned accessed by {request.user.username}")
    
    # Get filter parameters from request
    from_date_str = request.GET.get('from', None)
    to_date_str = request.GET.get('to', None)
    
    # Parse date parameters
    from_date = None
    to_date = None
    
    if from_date_str:
        try:
            from_date = datetime.strptime(from_date_str, '%Y-%m-%d').date()
        except ValueError:
            messages.error(request, 'Invalid from date format', extra_tags='danger')
    
    if to_date_str:
        try:
            to_date = datetime.strptime(to_date_str, '%Y-%m-%d').date()
        except ValueError:
            messages.error(request, 'Invalid to date format', extra_tags='danger')
    
    # Get reports assigned to current auditor with optimized query
    assigned_reports = AnonymousReport.objects.filter(
        assigned_agent=request.user
    ).order_by('-last_updated')

    # Apply date filtering if dates are provided
    if from_date:
        assigned_reports = assigned_reports.filter(date_submitted__date__gte=from_date)

    if to_date:
        assigned_reports = assigned_reports.filter(date_submitted__date__lte=to_date)

    # All overall stats in one query (was 2 separate queries)
    all_stats = AnonymousReport.objects.filter(assigned_agent=request.user).aggregate(
        total=Count('pk'),
        investigating=Count('pk', filter=Q(status='investigating')),
        pending=Count('pk', filter=Q(status='pending')),
        resolved=Count('pk', filter=Q(status='resolved')),
    )
    total_received = all_stats['total'] or 0
    investigating_reports = all_stats['investigating'] or 0
    pending_reviews = all_stats['pending'] or 0
    resolved_reports = all_stats['resolved'] or 0

    # Calculate percentage changes based on previous month's data
    current_month = timezone.now().replace(day=1)
    previous_month = (current_month - timedelta(days=1)).replace(day=1)

    # Current & previous month stats in a single aggregation (was 4 separate queries)
    monthly_stats = AnonymousReport.objects.filter(assigned_agent=request.user).aggregate(
        curr_total=Count('pk', filter=Q(
            date_submitted__year=current_month.year,
            date_submitted__month=current_month.month,
        )),
        curr_investigating=Count('pk', filter=Q(
            status='investigating',
            date_submitted__year=current_month.year,
            date_submitted__month=current_month.month,
        )),
        curr_resolved=Count('pk', filter=Q(
            status='resolved',
            date_submitted__year=current_month.year,
            date_submitted__month=current_month.month,
        )),
        prev_total=Count('pk', filter=Q(
            date_submitted__year=previous_month.year,
            date_submitted__month=previous_month.month,
        )),
        prev_investigating=Count('pk', filter=Q(
            status='investigating',
            date_submitted__year=previous_month.year,
            date_submitted__month=previous_month.month,
        )),
        prev_resolved=Count('pk', filter=Q(
            status='resolved',
            date_submitted__year=previous_month.year,
            date_submitted__month=previous_month.month,
        )),
    )
    current_month_total      = monthly_stats['curr_total'] or 0
    previous_month_total     = monthly_stats['prev_total'] or 0
    current_month_counts  = {
        'investigating': monthly_stats['curr_investigating'] or 0,
        'resolved':      monthly_stats['curr_resolved'] or 0,
    }
    previous_month_counts = {
        'investigating': monthly_stats['prev_investigating'] or 0,
        'resolved':      monthly_stats['prev_resolved'] or 0,
    }

    # Calculate percentage changes
    if previous_month_total > 0:
        received_change = round(((current_month_total - previous_month_total) / previous_month_total) * 100, 1)
    else:
        received_change = 100 if current_month_total > 0 else 0

    prev_investigating = previous_month_counts['investigating'] or 0
    curr_investigating = current_month_counts['investigating'] or 0
    if prev_investigating > 0:
        investigating_change = round(((curr_investigating - prev_investigating) / prev_investigating) * 100, 1)
    else:
        investigating_change = 100 if curr_investigating > 0 else 0

    prev_resolved = previous_month_counts['resolved'] or 0
    curr_resolved = current_month_counts['resolved'] or 0
    if prev_resolved > 0:
        resolved_change = round(((curr_resolved - prev_resolved) / prev_resolved) * 100, 1)
    else:
        resolved_change = 100 if curr_resolved > 0 else 0
    
    context = {
        'assigned_reports': assigned_reports,
        'total_received': total_received,
        'investigating_reports': investigating_reports,
        'pending_reviews': pending_reviews,
        'resolved_reports': resolved_reports,
        'received_change': received_change,
        'investigating_change': investigating_change,
        'resolved_change': resolved_change,
        'current_user': request.user,
        'from_date': from_date_str,
        'to_date': to_date_str,
    }
    return render(request, 'audit/assigned.html', context)


@login_required
@require_http_methods(["GET"])
def assigned_data_api(request):
    """AJAX endpoint for live refresh of assigned reports data (hot-reload)."""
    try:
        # Get reports assigned to current auditor
        assigned_reports = AnonymousReport.objects.filter(
            assigned_agent=request.user
        ).order_by('-last_updated')

        # Calculate statistics
        total_received = assigned_reports.count()
        status_counts = assigned_reports.aggregate(
            investigating=Count('pk', filter=Q(status='investigating')),
            pending=Count('pk', filter=Q(status='pending')),
            resolved=Count('pk', filter=Q(status='resolved'))
        )

        investigating_reports = status_counts['investigating'] or 0
        pending_reviews = status_counts['pending'] or 0
        resolved_reports = status_counts['resolved'] or 0

        # Calculate percentage changes
        current_month = timezone.now().replace(day=1)
        previous_month = (current_month - timedelta(days=1)).replace(day=1)

        current_month_reports = AnonymousReport.objects.filter(
            assigned_agent=request.user,
            date_submitted__year=current_month.year,
            date_submitted__month=current_month.month
        )
        current_month_total = current_month_reports.count()

        previous_month_reports = AnonymousReport.objects.filter(
            assigned_agent=request.user,
            date_submitted__year=previous_month.year,
            date_submitted__month=previous_month.month
        )
        previous_month_total = previous_month_reports.count()

        if previous_month_total > 0:
            received_change = round(((current_month_total - previous_month_total) / previous_month_total) * 100, 1)
        else:
            received_change = 100 if current_month_total > 0 else 0

        # Serialize reports
        reports_data = []
        for report in assigned_reports:
            reports_data.append({
                'id': report.reference_number,
                'priority': (report.priority or 'medium').capitalize(),
                'priority_class': report.priority or 'medium',
                'report_title': report.report_title[:30] if report.report_title else '',
                'deadline': str(report.investigation_deadline) if report.investigation_deadline else '',
                'responsible_dept': report.responsible_dept or 'N/A',
                'crime_category': report.crime_category or '',
                'status': report.get_status_display_custom(),
                'status_class': report.status,
            })

        return JsonResponse({
            'success': True,
            'stats': {
                'total_received': total_received,
                'investigating_reports': investigating_reports,
                'pending_reviews': pending_reviews,
                'resolved_reports': resolved_reports,
                'received_change': received_change,
            },
            'reports': reports_data,
        })

    except Exception as e:
        logger.error(f"Error in assigned_data_api: {str(e)}")
        return JsonResponse({'error': 'An unexpected error occurred'}, status=500)


# Anonymous reporting view
def reportAnon(request):
    reference_number = None
    submitted = False

    if request.method == 'POST':
        form = AnonymousReportForm(request.POST, request.FILES)
        if form.is_valid():
            instance = form.save()
            reference_number = instance.reference_number
            submitted = True

            # Create audit log for anonymous report submission
            AuditLog.objects.create(
                report=instance,
                action_type='report_submitted',
                details=f"Anonymous report {instance.reference_number} submitted"
            )

            messages.success(request, f'Report submitted successfully! Reference: {reference_number}', extra_tags='success')

            # Redirect authenticated admin/auditor users to admin dashboard
            if request.user.is_authenticated and request.user.role in ['Admin', 'Senior Auditor']:
                return redirect('admin_dash')

            # For anonymous users, show the modal
            form = AnonymousReportForm()  # Reset form after successful save
        else:
            messages.error(request, 'Please correct the errors below.', extra_tags='danger')
    else:
        form = AnonymousReportForm()

    return render(request, 'user/reportAnon.html', {
        'form': form,
        'reference_number': reference_number,
        'submitted': submitted
    })

# AJAX view to get report details
@login_required
@require_http_methods(["POST", "GET"])
def get_report_details(request):
    """Get detailed information about a specific report"""
    logger.debug(f"get_report_details called - Method: {request.method}, Path: {request.path}")

    try:
        # Handle both POST and GET for debugging
        if request.method == "POST":
            data = json.loads(request.body)
            report_id = data.get('report_id')
        else:
            report_id = request.GET.get('report_id')

        logger.debug(f"Looking for report with ID: {report_id}")

        # Get the report by reference_number (all reports now use AnonymousReport)
        report = AnonymousReport.objects.select_related('assigned_agent').get(reference_number=report_id)
        logger.debug(f"Found report: {report.reference_number}")

        response_data = {
            'id': report.reference_number,
            'report_title': report.report_title,
            'what_happened': report.what_happened,
            'where_committed': report.where_committed,
            'who_involved': report.who_involved,
            'when_committed': report.when_committed.strftime('%Y-%m-%d') if report.when_committed else '',
            'amount_involved': report.amount_involved,
            'property_damaged': report.property_damaged,
            'responsible_dept': report.responsible_dept,
            'crime_category': report.crime_category,
            'specify_other': report.specify_other,
            'evidence': report.evidence.name if report.evidence else 'No evidence',
            'reporter_name': report.reporter_name or 'Anonymous',
            'reporter_email': report.reporter_email or 'N/A',
            'reporter_phone': report.reporter_phone or 'N/A',
            'date_submitted': timezone.localtime(report.date_submitted).strftime('%Y-%m-%d %H:%M:%S'),
            'status': report.get_status_display_custom(),
            'assigned_auditor': f"{report.assigned_agent.first_name} {report.assigned_agent.last_name}" if report.assigned_agent else 'Unassigned',
            'feedback_notes': report.feedback_notes or '',
            'feedback_status': report.feedback_status or '',
            'feedback_updated': report.last_updated.strftime('%Y-%m-%d %H:%M:%S') if report.last_updated else None
        }

        return JsonResponse(response_data)

    except AnonymousReport.DoesNotExist:
        logger.error(f"Report not found: {report_id}")
        return JsonResponse({'error': 'Report not found'}, status=404)
    except json.JSONDecodeError as e:
        logger.error(f"JSON decode error: {str(e)}")
        return JsonResponse({'error': 'Invalid JSON in request body'}, status=400)
    except Exception as e:
        logger.error(f"Error getting report details: {str(e)}")
        return JsonResponse({'error': 'An unexpected error occurred'}, status=500)

@login_required
@senior_auditor_required
@require_http_methods(["POST"])
def assign_auditor(request):
    """Assign an auditor to a report"""
    try:
        data = json.loads(request.body)
        report_id = data.get('report_id')
        auditor_id = data.get('auditor_id')

        # Get the report and auditor
        report = AnonymousReport.objects.get(reference_number=report_id)
        auditor = User.objects.get(id=auditor_id, groups__name='Auditors')

        # Update the report with assignment information
        old_status = report.status
        report.assigned_agent = auditor
        report.status = 'investigating'
        report.assigned_at = timezone.now()

        priority = data.get('priority', 'medium')
        report.priority = priority
        deadline_months = data.get('deadline_months', '')
        if deadline_months:
            try:
                months = int(deadline_months)
                report.investigation_deadline = (
                    timezone.now() + timedelta(days=months * 30)
                ).date()
            except (ValueError, TypeError):
                pass

        report.save()

        deadline_str = str(report.investigation_deadline) if report.investigation_deadline else 'not set'
        AuditLog.objects.create(
            user=request.user,
            report=report,
            action_type='report_assigned',
            details=(
                f"Report {report.reference_number} assigned to "
                f"{auditor.first_name} {auditor.last_name}. "
                f"Priority: {priority}. Deadline: {deadline_str}. "
                f"Status changed from '{old_status}' to 'investigating'."
            )
        )

        return JsonResponse({
            'success': True,
            'reference_number': report.reference_number,
            'status': report.status,
            'status_display': report.get_status_display_custom(),
            'assigned_auditor': f"{auditor.first_name} {auditor.last_name}",
            'assigned_auditor_id': auditor.id,
            'priority': priority,
            'investigation_deadline': str(report.investigation_deadline) if report.investigation_deadline else '',
        })

    except AnonymousReport.DoesNotExist:
        return JsonResponse({'error': 'Report not found'}, status=404)
    except User.DoesNotExist:
        return JsonResponse({'error': 'Invalid auditor selected'}, status=400)
    except Exception as e:
        logger.error(f"Error assigning report: {str(e)}")
        return JsonResponse({'error': 'An unexpected error occurred'}, status=500)

@login_required
@require_http_methods(["POST"])
def update_report_status(request):
    """Update the status of a report"""
    try:
        data = json.loads(request.body)
        report_id = data.get('report_id')
        status = data.get('status')

        # Validate status value against known choices
        valid_statuses = [s[0] for s in AnonymousReport.STATUS_CHOICES]
        if status not in valid_statuses:
            return JsonResponse({'error': f"Invalid status '{status}'"}, status=400)

        # Get the report by reference_number
        report = AnonymousReport.objects.get(reference_number=report_id)

        # Authorization: only senior auditors or the assigned auditor may change status
        if not (is_senior_auditor(request.user) or report.assigned_agent == request.user):
            return JsonResponse({'error': 'Unauthorized to change report status'}, status=403)

        old_status = report.status
        report.status = status
        report.save(update_fields=['status', 'last_updated'])

        # Create audit log
        AuditLog.objects.create(
            user=request.user,
            report=report,
            action_type='status_changed',
            details=f"Report {report_id} status changed from {old_status} to {status}"
        )

        return JsonResponse({'success': True})

    except AnonymousReport.DoesNotExist:
        return JsonResponse({'error': 'Report not found'}, status=404)
    except Exception as e:
        logger.error(f"Error updating report status: {str(e)}")
        return JsonResponse({'error': 'An unexpected error occurred'}, status=500)

@login_required
@require_http_methods(["GET", "POST"])
def get_auditors_list(request):
    """Get list of all auditors"""
    try:
        auditors = User.objects.filter(groups__name='Auditors').values('id', 'first_name', 'last_name', 'email')
        return JsonResponse({'auditors': list(auditors)})
    
    except Exception as e:
        return JsonResponse({'error': 'An unexpected error occurred'}, status=500)

@login_required
@require_http_methods(["POST"])
def resolve_report(request):
    """Resolve a report (for auditors)"""
    try:
        data = json.loads(request.body)
        report_id = data.get('report_id')

        # Get the report by reference_number
        report = AnonymousReport.objects.get(reference_number=report_id)

        # Verify that the current user is assigned to this report
        if report.assigned_agent != request.user:
            return JsonResponse({'error': 'You are not assigned to this report'}, status=403)

        # Update the status to resolved
        report.status = 'resolved'
        report.save()

        # Create audit log
        AuditLog.objects.create(
            user=request.user,
            report=report,
            action_type='report_resolved',
            details=f"Report {report_id} resolved by {request.user.first_name} {request.user.last_name}"
        )

        return JsonResponse({'success': True})

    except AnonymousReport.DoesNotExist:
        return JsonResponse({'error': 'Report not found'}, status=404)
    except Exception as e:
        logger.error(f"Error resolving report: {str(e)}")
        return JsonResponse({'error': 'An unexpected error occurred'}, status=500)

@login_required
@require_http_methods(["POST"])
def flag_report(request):
    """Flag a report for attention (for auditors)"""
    try:
        data = json.loads(request.body)
        report_id = data.get('report_id')
        reason = data.get('reason', '')

        # Get the report by reference_number
        report = AnonymousReport.objects.get(reference_number=report_id)

        # Verify that the current user is assigned to this report
        if report.assigned_agent != request.user:
            return JsonResponse({'error': 'You are not assigned to this report'}, status=403)

        # Create audit log for flagging
        AuditLog.objects.create(
            user=request.user,
            report=report,
            action_type='report_flagged',
            details=f"Report {report_id} flagged by {request.user.first_name} {request.user.last_name}. Reason: {reason}"
        )

        return JsonResponse({'success': True})

    except AnonymousReport.DoesNotExist:
        return JsonResponse({'error': 'Report not found'}, status=404)
    except Exception as e:
        logger.error(f"Error flagging report: {str(e)}")
        return JsonResponse({'error': 'An unexpected error occurred'}, status=500)

@require_http_methods(["POST"])
@login_required
@audit_agent_required
def submit_feedback(request):
    """Submit feedback for a report (both draft and final) - supports multiple feedback instances"""
    try:
        data = json.loads(request.body)
        report_id = data.get('report_id')
        notes = data.get('notes', '').strip()
        is_draft = data.get('is_draft', False)

        # Get the report by reference_number
        report = get_object_or_404(AnonymousReport, reference_number=report_id)

        # Verify that the current user is assigned to this report
        if report.assigned_agent != request.user:
            return JsonResponse({'success': False, 'message': 'You are not assigned to this report'}, status=403)

        # Check if report is already approved/resolved - prevent further feedback
        if report.status == 'resolved' and not is_draft:
            return JsonResponse({
                'success': False,
                'message': 'Cannot submit feedback for an approved report'
            }, status=403)

        # If submitting (not draft), create a new FeedbackHistory entry
        if not is_draft:
            # Create new feedback history entry
            FeedbackHistory.objects.create(
                report=report,
                auditor=request.user,
                feedback_notes=notes,
                status='submitted',
                date_submitted=timezone.now()
            )

            # Update report status to pending (awaiting senior auditor review)
            report.status = 'pending'
            report.feedback_status = 'submitted'
            report.feedback_notes = notes  # Keep for backward compatibility
            report.save()

            # Create audit log
            AuditLog.objects.create(
                user=request.user,
                report=report,
                action_type='feedback_submitted',
                details=f"Feedback submitted for report {report_id}"
            )

            return JsonResponse({
                'success': True,
                'message': 'Feedback submitted successfully!'
            })
        else:
            # For drafts, update or create draft feedback history
            draft_feedback, created = FeedbackHistory.objects.get_or_create(
                report=report,
                auditor=request.user,
                status='draft',
                defaults={'feedback_notes': notes}
            )

            if not created:
                draft_feedback.feedback_notes = notes
                draft_feedback.save()

            # Update report for backward compatibility
            report.feedback_notes = notes
            report.feedback_status = 'draft'
            report.save()

            return JsonResponse({
                'success': True,
                'message': 'Draft saved successfully!'
            })

    except Exception as e:
        logger.error(f"Error submitting feedback: {str(e)}")
        return JsonResponse({'success': False, 'message': 'An unexpected error occurred'}, status=500)

@require_http_methods(["GET"])
@login_required
@audit_agent_required
def get_draft_feedback(request):
    """Retrieve draft feedback for a report"""
    try:
        report_id = request.GET.get('report_id')

        # Get the report by reference_number
        report = get_object_or_404(AnonymousReport, reference_number=report_id)

        # Verify that the current user is assigned to this report
        if report.assigned_agent != request.user:
            return JsonResponse({'error': 'You are not assigned to this report'}, status=403)

        # Try to get draft from FeedbackHistory first
        try:
            draft_feedback = FeedbackHistory.objects.get(
                report=report,
                auditor=request.user,
                status='draft'
            )
            return JsonResponse({
                'feedback_notes': draft_feedback.feedback_notes,
                'feedback_status': 'draft',
                'last_updated': draft_feedback.date_created.strftime('%Y-%m-%d %H:%M:%S')
            })
        except FeedbackHistory.DoesNotExist:
            # Fallback to old method for backward compatibility
            return JsonResponse({
                'feedback_notes': report.feedback_notes if report.feedback_status == 'draft' else '',
                'feedback_status': report.feedback_status,
                'last_updated': report.last_updated.strftime('%Y-%m-%d %H:%M:%S') if report.last_updated else None
            })

    except Exception as e:
        logger.error(f"Error retrieving draft: {str(e)}")
        return JsonResponse({'error': 'An unexpected error occurred'}, status=500)

# New view for approving reports
@require_http_methods(["POST"])
@login_required
@senior_auditor_required
def approve_report(request):
    """Approve a report and mark it as resolved - requires comment"""
    try:
        data = json.loads(request.body)
        report_id = data.get('report_id')
        comment = data.get('comment', '').strip()

        # Validate that comment is provided
        if not comment:
            return JsonResponse({'success': False, 'message': 'Comment is required when approving a report'}, status=400)

        # Get the report
        report = get_object_or_404(AnonymousReport, reference_number=report_id)

        # Update the status to resolved
        old_status = report.status
        report.status = 'resolved'
        report.save()

        # Create audit log with comment
        AuditLog.objects.create(
            user=request.user,
            report=report,
            action_type='report_approved',
            details=f"Report {report_id} approved and status changed from {old_status} to resolved. Comment: {comment}"
        )

        return JsonResponse({'success': True, 'message': 'Report approved successfully!'})

    except Exception as e:
        logger.error(f"Error approving report: {str(e)}")
        return JsonResponse({'success': False, 'message': 'An unexpected error occurred'}, status=500)

# New view for redoing reports
@require_http_methods(["POST"])
@login_required
@senior_auditor_required
def redo_report(request):
    """Redo a report by reassigning it to the same auditor - requires comment"""
    try:
        data = json.loads(request.body)
        report_id = data.get('report_id')
        comment = data.get('comment', '').strip()

        # Validate that comment is provided
        if not comment:
            return JsonResponse({'success': False, 'message': 'Comment is required when requesting rework'}, status=400)

        # Get the report
        report = get_object_or_404(AnonymousReport, reference_number=report_id)

        # Store the current auditor for logging
        current_auditor = report.assigned_agent

        # Update the status to investigating
        old_status = report.status
        report.status = 'investigating'
        report.save()

        # Create audit log with comment
        AuditLog.objects.create(
            user=request.user,
            report=report,
            action_type='report_rejected',
            details=f"Report {report_id} marked for rework and reassigned to {current_auditor.first_name} {current_auditor.last_name}. Status changed from {old_status} to investigating. Comment: {comment}"
        )

        return JsonResponse({'success': True, 'message': 'Report marked for rework successfully!'})

    except Exception as e:
        logger.error(f"Error redoing report: {str(e)}")
        return JsonResponse({'success': False, 'message': 'An unexpected error occurred'}, status=500)


# ==================== Messaging Feature Views ====================

@require_http_methods(["POST"])
@login_required
def send_message(request):
    """Send a message regarding a specific report"""
    try:
        data = json.loads(request.body)
        report_id = data.get('report_id')
        message_text = data.get('message')

        if not message_text:
            return JsonResponse({'error': 'Message text is required'}, status=400)

        # Get the report
        report = AnonymousReport.objects.get(reference_number=report_id)

        # Determine recipient based on sender's role
        if is_audit_agent(request.user):
            # Route to the senior auditor who assigned this specific report
            assignment_log = (
                AuditLog.objects.filter(report=report, action_type='report_assigned')
                .select_related('user')
                .order_by('-timestamp')
                .first()
            )
            recipient = None
            if assignment_log and assignment_log.user and is_senior_auditor(assignment_log.user):
                recipient = assignment_log.user
            if not recipient:
                # Fallback: any senior auditor
                recipient = User.objects.filter(groups__name='Senior Auditors').first()
            if not recipient:
                return JsonResponse({'error': 'No senior auditor found'}, status=400)
        elif is_senior_auditor(request.user):
            # If sender is senior auditor, send to the assigned auditor
            recipient = report.assigned_agent
        else:
            return JsonResponse({'error': 'Unauthorized to send messages'}, status=403)

        # Create the message
        message = AuditMessage.objects.create(
            report=report,
            sender=request.user,
            recipient=recipient,
            message_text=message_text
        )

        # Create audit log
        AuditLog.objects.create(
            user=request.user,
            report=report,
            action_type='message_sent',
            details=f"Message sent from {request.user.first_name} {request.user.last_name} to {recipient.first_name} {recipient.last_name} regarding report {report_id}"
        )

        return JsonResponse({
            'success': True,
            'message_id': message.id,
            'timestamp': message.timestamp.strftime('%Y-%m-%d %H:%M:%S'),
            'sender_name': f"{request.user.first_name} {request.user.last_name}"
        })

    except AnonymousReport.DoesNotExist:
        return JsonResponse({'error': 'Report not found'}, status=404)
    except Exception as e:
        logger.error(f"Error sending message: {str(e)}")
        return JsonResponse({'error': 'An unexpected error occurred'}, status=500)


@require_http_methods(["GET"])
@login_required
def get_messages(request, report_id):
    """Get all messages for a specific report"""
    try:
        # Get the report
        report = AnonymousReport.objects.get(reference_number=report_id)

        # Check authorization: only assigned auditor or senior auditors can view messages
        if not (report.assigned_agent == request.user or is_senior_auditor(request.user)):
            return JsonResponse({'error': 'Unauthorized to view messages'}, status=403)

        # Get all messages for this report
        messages = AuditMessage.objects.filter(
            report=report
        ).select_related('sender', 'recipient').order_by('timestamp')

        # Mark messages as read if current user is the recipient
        messages.filter(recipient=request.user, is_read=False).update(is_read=True)

        # Serialize messages
        messages_data = []
        for msg in messages:
            messages_data.append({
                'id': msg.id,
                'sender_name': f"{msg.sender.first_name} {msg.sender.last_name}",
                'sender_role': msg.sender.role,
                'recipient_name': f"{msg.recipient.first_name} {msg.recipient.last_name}",
                'message_text': msg.message_text,
                'timestamp': msg.timestamp.strftime('%Y-%m-%d %H:%M:%S'),
                'is_read': msg.is_read,
                'is_sent_by_me': msg.sender == request.user
            })

        return JsonResponse({
            'success': True,
            'messages': messages_data
        })

    except AnonymousReport.DoesNotExist:
        return JsonResponse({'error': 'Report not found'}, status=404)
    except Exception as e:
        logger.error(f"Error fetching messages: {str(e)}")
        return JsonResponse({'error': 'An unexpected error occurred'}, status=500)


@login_required
def get_unread_message_count(request):
    """Get count of unread messages for the current user"""
    try:
        unread_count = AuditMessage.objects.filter(
            recipient=request.user,
            is_read=False
        ).count()

        return JsonResponse({
            'success': True,
            'unread_count': unread_count
        })

    except Exception as e:
        logger.error(f"Error getting unread count: {str(e)}")
        return JsonResponse({'error': 'An unexpected error occurred'}, status=500)


@require_http_methods(["GET"])
@login_required
def get_feedback_history(request, report_id):
    """Get all feedback submissions for a specific report"""
    try:
        # Get the report
        report = AnonymousReport.objects.get(reference_number=report_id)

        # Check authorization: only assigned auditor or senior auditors can view
        if not (report.assigned_agent == request.user or is_senior_auditor(request.user)):
            return JsonResponse({'error': 'Unauthorized to view feedback history'}, status=403)

        # Get all submitted feedback (not drafts)
        feedback_list = FeedbackHistory.objects.filter(
            report=report,
            status='submitted'
        ).select_related('auditor').order_by('date_submitted')

        # Serialize feedback
        feedback_data = []
        for feedback in feedback_list:
            feedback_data.append({
                'id': feedback.id,
                'auditor_name': f"{feedback.auditor.first_name} {feedback.auditor.last_name}",
                'feedback_notes': feedback.feedback_notes,
                'date_submitted': feedback.date_submitted.strftime('%Y-%m-%d %H:%M:%S') if feedback.date_submitted else None
            })

        return JsonResponse({
            'success': True,
            'feedback_history': feedback_data,
            'total_count': len(feedback_data)
        })

    except AnonymousReport.DoesNotExist:
        return JsonResponse({'error': 'Report not found'}, status=404)
    except Exception as e:
        logger.error(f"Error fetching feedback history: {str(e)}")
        return JsonResponse({'error': 'An unexpected error occurred'}, status=500)


@require_http_methods(["GET"])
@login_required
def get_action_comments(request, report_id):
    """Get all action comments (approve, redo, reassign) for a specific report"""
    try:
        # Get the report
        report = AnonymousReport.objects.get(reference_number=report_id)

        # Check authorization: only assigned auditor or senior auditors can view
        if not (report.assigned_agent == request.user or is_senior_auditor(request.user)):
            return JsonResponse({'error': 'Unauthorized to view action comments'}, status=403)

        # Get action logs with comments (approve, redo, reassign)
        action_logs = AuditLog.objects.filter(
            report=report,
            action_type__in=['report_approved', 'report_rejected', 'report_reassigned']
        ).select_related('user').order_by('timestamp')

        # Serialize action comments
        comments_data = []
        for log in action_logs:
            # Extract comment from details if present
            details = log.details
            comment = ''

            # Parse comment from details string
            if 'Comment:' in details:
                comment = details.split('Comment:')[-1].strip()

            action_display = {
                'report_approved': 'Approved',
                'report_rejected': 'Requested Rework',
                'report_reassigned': 'Reassigned'
            }.get(log.action_type, log.get_action_type_display())

            comments_data.append({
                'id': log.id,
                'action': action_display,
                'user_name': f"{log.user.first_name} {log.user.last_name}" if log.user else 'System',
                'comment': comment,
                'timestamp': log.timestamp.strftime('%Y-%m-%d %H:%M:%S')
            })

        return JsonResponse({
            'success': True,
            'action_comments': comments_data,
            'total_count': len(comments_data)
        })

    except AnonymousReport.DoesNotExist:
        return JsonResponse({'error': 'Report not found'}, status=404)
    except Exception as e:
        logger.error(f"Error fetching action comments: {str(e)}")
        return JsonResponse({'error': 'An unexpected error occurred'}, status=500)


@login_required
@senior_auditor_required
def analytics_dashboard(request):
    """
    Comprehensive analytics dashboard for senior auditor
    Provides detailed visualizations and insights about all reports
    """
    try:
        from datetime import datetime, timedelta
        from django.db.models import Avg, Count, Q, F
        from django.db.models.functions import TruncMonth
        import json

        # Serve cached analytics data when available (5 min TTL).
        # The analytics view is read-only and expensive; stale-by-5-min is fine.
        cached_analytics = cache.get('analytics:dashboard')
        if cached_analytics is not None:
            return render(request, 'audit/analytics.html', {
                'analytics': cached_analytics,
                'current_user': request.user,
            })

        # Get date ranges
        today = timezone.now().date()
        one_month_ago = today - timedelta(days=30)
        twelve_months_ago = today - timedelta(days=365)

        # ========== Basic Statistics ==========
        total_reports = AnonymousReport.objects.count()

        status_counts = AnonymousReport.objects.aggregate(
            new=Count('pk', filter=Q(status='new')),
            investigating=Count('pk', filter=Q(status='investigating')),
            pending=Count('pk', filter=Q(status='pending')),
            resolved=Count('pk', filter=Q(status='resolved')),
            referred=Count('pk', filter=Q(status='referred'))
        )

        pending_reports = status_counts['pending'] or 0
        investigating_reports = status_counts['investigating'] or 0
        resolved_reports = status_counts['resolved'] or 0

        # Calculate resolution rate
        total_completed = resolved_reports + (status_counts['referred'] or 0)
        resolution_rate = round((resolved_reports / total_reports * 100), 1) if total_reports > 0 else 0

        # Active auditors (those with at least one assigned report)
        active_auditors = User.objects.filter(
            groups__name='Auditors',
            assigned_anonymous_reports__isnull=False
        ).distinct().count()

        # High priority reports (pending > 7 days)
        seven_days_ago = timezone.now() - timedelta(days=7)
        high_priority_count = AnonymousReport.objects.filter(
            status__in=['investigating', 'pending'],
            date_submitted__lt=seven_days_ago
        ).count()

        # Average resolution time
        resolved_with_dates = AnonymousReport.objects.filter(
            status='resolved',
            date_submitted__isnull=False
        ).annotate(
            days_to_resolve=F('last_updated') - F('date_submitted')
        )

        if resolved_with_dates.exists():
            avg_days = resolved_with_dates.aggregate(
                avg=Avg('days_to_resolve')
            )['avg']
            avg_resolution_days = round(avg_days.days) if avg_days else 0
        else:
            avg_resolution_days = 0

        # Reports change percentage (compare current month to last month)
        current_month_reports = AnonymousReport.objects.filter(
            date_submitted__gte=today.replace(day=1)
        ).count()

        last_month_start = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
        last_month_end = today.replace(day=1) - timedelta(days=1)
        last_month_reports = AnonymousReport.objects.filter(
            date_submitted__range=[last_month_start, last_month_end]
        ).count()

        reports_change = round(((current_month_reports - last_month_reports) / last_month_reports * 100), 1) if last_month_reports > 0 else 0

        # ========== Time Series Data (Last 12 Months) ==========
        monthly_data = AnonymousReport.objects.filter(
            date_submitted__gte=twelve_months_ago
        ).annotate(
            month=TruncMonth('date_submitted')
        ).values('month').annotate(
            count=Count('id')
        ).order_by('month')

        monthly_resolved = AnonymousReport.objects.filter(
            status='resolved',
            last_updated__gte=twelve_months_ago
        ).annotate(
            month=TruncMonth('last_updated')
        ).values('month').annotate(
            count=Count('id')
        ).order_by('month')

        # Convert queryset results to O(1) dict lookups before iterating 12 months
        monthly_data_dict = {
            (item['month'].year, item['month'].month): item['count']
            for item in monthly_data
        }
        monthly_resolved_dict = {
            (item['month'].year, item['month'].month): item['count']
            for item in monthly_resolved
        }

        months_labels = []
        reports_per_month = []
        resolved_per_month = []

        for i in range(12):
            month_date = today - timedelta(days=30*i)
            month_label = month_date.strftime('%b %Y')
            months_labels.insert(0, month_label)

            key = (month_date.year, month_date.month)
            reports_per_month.insert(0, monthly_data_dict.get(key, 0))
            resolved_per_month.insert(0, monthly_resolved_dict.get(key, 0))

        # ========== Status Distribution ==========
        status_labels = ['New', 'Investigating', 'Pending', 'Resolved', 'Referred']
        status_counts_list = [
            status_counts['new'] or 0,
            status_counts['investigating'] or 0,
            status_counts['pending'] or 0,
            status_counts['resolved'] or 0,
            status_counts['referred'] or 0
        ]

        # ========== Department Breakdown ==========
        department_data = AnonymousReport.objects.values('responsible_dept').annotate(
            count=Count('id')
        ).order_by('-count')[:10]

        department_labels = [item['responsible_dept'] or 'Unknown' for item in department_data]
        department_counts = [item['count'] for item in department_data]

        # ========== Auditor Performance ==========
        auditor_stats = User.objects.filter(groups__name='Auditors').annotate(
            total_assigned=Count('assigned_anonymous_reports'),
            resolved_count=Count('assigned_anonymous_reports', filter=Q(assigned_anonymous_reports__status='resolved')),
            investigating_count=Count('assigned_anonymous_reports', filter=Q(assigned_anonymous_reports__status='investigating'))
        ).filter(total_assigned__gt=0).order_by('-resolved_count')[:10]

        auditor_names = [f"{auditor.first_name} {auditor.last_name}" for auditor in auditor_stats]
        auditor_resolved = [auditor.resolved_count for auditor in auditor_stats]
        auditor_investigating = [auditor.investigating_count for auditor in auditor_stats]

        # ========== Crime Category Distribution ==========
        crime_category_data = AnonymousReport.objects.values('crime_category').annotate(
            count=Count('id')
        ).order_by('-count')[:6]

        crime_category_labels = [item['crime_category'] or 'Unknown' for item in crime_category_data]
        crime_category_counts = [item['count'] for item in crime_category_data]

        # ========== Recent High-Priority Reports ==========
        recent_reports = AnonymousReport.objects.filter(
            date_submitted__lt=seven_days_ago,
            status__in=['investigating', 'pending']
        ).select_related('assigned_agent').order_by('-date_submitted')[:10]

        recent_reports_data = []
        for report in recent_reports:
            days_open = (timezone.now().date() - report.date_submitted.date()).days
            status_colors = {
                'investigating': '#f39c12',
                'pending': '#e74c3c',
                'resolved': '#27ae60'
            }

            recent_reports_data.append({
                'id': report.reference_number,
                'title': report.report_title,
                'department': report.responsible_dept,
                'status': report.get_status_display_custom(),
                'status_color': status_colors.get(report.status, '#95a5a6'),
                'assigned_to': f"{report.assigned_agent.first_name} {report.assigned_agent.last_name}" if report.assigned_agent else 'Unassigned',
                'days_open': days_open
            })

        # ========== Prepare Context ==========
        context = {
            'analytics': {
                'total_reports': total_reports,
                'pending_reports': pending_reports,
                'investigating_reports': investigating_reports,
                'resolved_reports': resolved_reports,
                'resolution_rate': resolution_rate,
                'active_auditors': active_auditors,
                'high_priority_count': high_priority_count,
                'avg_resolution_days': avg_resolution_days,
                'reports_change': abs(reports_change),

                # Time series data
                'months_labels': safe_json(months_labels),
                'reports_per_month': safe_json(reports_per_month),
                'resolved_per_month': safe_json(resolved_per_month),

                # Status distribution
                'status_labels': safe_json(status_labels),
                'status_counts': safe_json(status_counts_list),

                # Department data
                'department_labels': safe_json(department_labels),
                'department_counts': safe_json(department_counts),

                # Auditor performance
                'auditor_names': safe_json(auditor_names),
                'auditor_resolved': safe_json(auditor_resolved),
                'auditor_investigating': safe_json(auditor_investigating),

                # Crime categories
                'crime_category_labels': safe_json(crime_category_labels),
                'crime_category_counts': safe_json(crime_category_counts),

                # Recent reports
                'recent_reports': recent_reports_data
            },
            'current_user': request.user
        }

        cache.set('analytics:dashboard', context['analytics'], 300)
        return render(request, 'audit/analytics.html', context)

    except Exception as e:
        logger.error(f"Error loading analytics dashboard: {str(e)}")
        messages.error(request, "An error occurred loading the analytics dashboard.")
        return redirect('admin_dash')


@require_http_methods(["GET"])
@login_required
@senior_auditor_required
def filter_reports_ajax(request):
    """AJAX endpoint for filtering reports without page reload"""
    try:
        # Get filter parameters
        filter_type = request.GET.get('filter', '')
        search_query = request.GET.get('search', '').strip()
        from_date_str = request.GET.get('from', '')
        to_date_str = request.GET.get('to', '')

        # Parse dates — return 400 if format is invalid
        try:
            from_date = datetime.strptime(from_date_str, '%Y-%m-%d').date() if from_date_str else None
            to_date = datetime.strptime(to_date_str, '%Y-%m-%d').date() if to_date_str else None
        except ValueError:
            return JsonResponse({'error': 'Invalid date format. Use YYYY-MM-DD.'}, status=400)

        # Initialize results
        reports_data = []
        show_reports_table = True
        show_audit_logs = False
        show_auditors_list = False

        # Handle different filter types
        if filter_type == 'audit_logs':
            show_reports_table = False
            show_audit_logs = True

            # Get audit logs with optimized query
            audit_logs_qs = AuditLog.objects.select_related(
                'user', 'report', 'audit_report'
            ).order_by('-timestamp')

            if from_date:
                audit_logs_qs = audit_logs_qs.filter(timestamp__date__gte=from_date)
            if to_date:
                audit_logs_qs = audit_logs_qs.filter(timestamp__date__lte=to_date)

            # Serialize audit logs
            for log in audit_logs_qs[:100]:  # Limit to 100 entries
                reports_data.append({
                    'type': 'audit_log',
                    'timestamp': log.timestamp.strftime('%d/%m/%Y %H:%M'),
                    'user': log.user.username if log.user else 'System',
                    'action': log.get_action_type_display(),
                    'details': log.details,
                    'report_id': log.report.reference_number if log.report else (log.audit_report.case_number if log.audit_report else 'N/A')
                })

        elif filter_type == 'auditors':
            show_reports_table = False
            show_auditors_list = True

            # Get auditors with statistics using AnonymousReport
            auditors = User.objects.filter(groups__name='Auditors').annotate(
                total_assigned=Coalesce(
                    Subquery(
                        AnonymousReport.objects.filter(
                            assigned_agent=OuterRef('pk')
                        ).values('assigned_agent').annotate(
                            count=Count('pk')
                        ).values('count')[:1]
                    ),
                    0
                ),
                investigating=Coalesce(
                    Subquery(
                        AnonymousReport.objects.filter(
                            assigned_agent=OuterRef('pk'),
                            status='investigating'
                        ).values('assigned_agent').annotate(
                            count=Count('pk')
                        ).values('count')[:1]
                    ),
                    0
                ),
                resolved=Coalesce(
                    Subquery(
                        AnonymousReport.objects.filter(
                            assigned_agent=OuterRef('pk'),
                            status='resolved'
                        ).values('assigned_agent').annotate(
                            count=Count('pk')
                        ).values('count')[:1]
                    ),
                    0
                )
            ).order_by('-total_assigned')

            # Serialize auditors
            for auditor in auditors:
                reports_data.append({
                    'type': 'auditor',
                    'name': f"{auditor.first_name} {auditor.last_name}",
                    'username': auditor.username,
                    'email': auditor.email,
                    'total_assigned': auditor.total_assigned,
                    'investigating': auditor.investigating,
                    'resolved': auditor.resolved
                })

        else:
            # Handle report filters (all, unassigned, anonymous, known) - using AnonymousReport only
            reports_qs = AnonymousReport.objects.select_related('assigned_agent').all()

            # Apply filter type
            if filter_type == 'unassigned':
                reports_qs = reports_qs.filter(assigned_agent__isnull=True)
            elif filter_type == 'anonymous':
                reports_qs = reports_qs.filter(
                    Q(reporter_name__isnull=True) | Q(reporter_name=''),
                    Q(reporter_email__isnull=True) | Q(reporter_email=''),
                    Q(reporter_phone__isnull=True) | Q(reporter_phone='')
                )
            elif filter_type == 'known':
                reports_qs = reports_qs.filter(
                    Q(reporter_name__isnull=False) & ~Q(reporter_name='') |
                    Q(reporter_email__isnull=False) & ~Q(reporter_email='') |
                    Q(reporter_phone__isnull=False) & ~Q(reporter_phone='')
                )

            # Apply search filter
            if search_query:
                reports_qs = reports_qs.filter(
                    Q(reference_number__icontains=search_query) |
                    Q(report_title__icontains=search_query) |
                    Q(responsible_dept__icontains=search_query) |
                    Q(assigned_agent__username__icontains=search_query) |
                    Q(assigned_agent__first_name__icontains=search_query) |
                    Q(assigned_agent__last_name__icontains=search_query)
                )

            # Apply date filters
            if from_date:
                reports_qs = reports_qs.filter(date_submitted__date__gte=from_date)
            if to_date:
                reports_qs = reports_qs.filter(date_submitted__date__lte=to_date)

            # Process all reports
            for report in reports_qs.order_by('-last_updated'):
                # Determine type based on assignment status
                report_type = 'anonymous' if not report.assigned_agent else 'audit'
                has_contact_info = bool(report.reporter_name or report.reporter_email or report.reporter_phone)

                reports_data.append({
                    'type': report_type,
                    'id': report.reference_number,
                    'report_title': report.report_title,
                    'responsible_dept': report.responsible_dept,
                    'when_committed': report.when_committed.strftime('%d/%m/%Y') if report.when_committed else 'N/A',
                    'date_submitted': report.date_submitted.strftime('%d/%m/%Y'),
                    'status': report.get_status_display_custom(),
                    'status_class': report.status,
                    'assigned_auditor': f"{report.assigned_agent.first_name} {report.assigned_agent.last_name}" if report.assigned_agent else 'Unassigned',
                    'assigned_auditor_id': report.assigned_agent.id if report.assigned_agent else None
                })

        # Calculate statistics
        total_reports = AnonymousReport.objects.count()
        status_counts = AnonymousReport.objects.aggregate(
            pending=Count('pk', filter=Q(status='pending')),
            investigating=Count('pk', filter=Q(status='investigating')),
            resolved=Count('pk', filter=Q(status='resolved'))
        )

        return JsonResponse({
            'success': True,
            'reports': reports_data,
            'show_reports_table': show_reports_table,
            'show_audit_logs': show_audit_logs,
            'show_auditors_list': show_auditors_list,
            'stats': {
                'total_reports': total_reports,
                'pending_reports': status_counts['pending'] or 0,
                'investigating_reports': status_counts['investigating'] or 0,
                'resolved_reports': status_counts['resolved'] or 0
            }
        })

    except Exception as e:
        logger.error(f"Error filtering reports via AJAX: {str(e)}")
        return JsonResponse({'error': 'An unexpected error occurred'}, status=500)


# ==================== DIRECTOR DASHBOARD ====================
@login_required
@director_required
def director_dashboard(request):
    """
    Comprehensive Director Dashboard - Executive-level overview of the entire system.
    Includes all existing analytics plus new metrics for directorate oversight.
    """
    try:
        from django.db.models import Avg, Min, Max, FloatField
        from django.db.models.functions import Cast

        today = timezone.now().date()
        now = timezone.now()
        one_month_ago = today - timedelta(days=30)
        twelve_months_ago = today - timedelta(days=365)
        seven_days_ago = now - timedelta(days=7)
        ninety_days_ago = today - timedelta(days=90)

        # ========== SECTION 1: Executive Summary Cards ==========
        total_reports = AnonymousReport.objects.count()

        status_counts = AnonymousReport.objects.aggregate(
            new=Count('pk', filter=Q(status='new')),
            investigating=Count('pk', filter=Q(status='investigating')),
            pending=Count('pk', filter=Q(status='pending')),
            resolved=Count('pk', filter=Q(status='resolved')),
            referred=Count('pk', filter=Q(status='referred'))
        )

        new_reports = status_counts['new'] or 0
        investigating_reports = status_counts['investigating'] or 0
        pending_reports = status_counts['pending'] or 0
        resolved_reports = status_counts['resolved'] or 0
        referred_reports = status_counts['referred'] or 0

        # Resolution rate
        resolution_rate = round((resolved_reports / total_reports * 100), 1) if total_reports > 0 else 0

        # Active auditors
        active_auditors = User.objects.filter(
            groups__name='Auditors',
            assigned_anonymous_reports__isnull=False
        ).distinct().count()

        total_auditors = User.objects.filter(groups__name='Auditors').count()

        # High priority reports — those explicitly assigned priority='high'
        high_priority_count = AnonymousReport.objects.filter(
            priority='high'
        ).count()

        # Average resolution time
        resolved_with_dates = AnonymousReport.objects.filter(
            status='resolved',
            date_submitted__isnull=False
        ).annotate(
            days_to_resolve=F('last_updated') - F('date_submitted')
        )

        if resolved_with_dates.exists():
            avg_days = resolved_with_dates.aggregate(avg=Avg('days_to_resolve'))['avg']
            avg_resolution_days = round(avg_days.days) if avg_days else 0
        else:
            avg_resolution_days = 0

        # Month-over-month change
        current_month_reports = AnonymousReport.objects.filter(
            date_submitted__gte=today.replace(day=1)
        ).count()

        last_month_start = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
        last_month_end = today.replace(day=1) - timedelta(days=1)
        last_month_reports = AnonymousReport.objects.filter(
            date_submitted__range=[last_month_start, last_month_end]
        ).count()

        reports_change = round(((current_month_reports - last_month_reports) / last_month_reports * 100), 1) if last_month_reports > 0 else 0
        reports_change_positive = reports_change >= 0

        # Real-time active sessions
        five_min_ago = now - timedelta(minutes=5)
        active_sessions = ActiveSession.objects.filter(
            last_activity__gte=five_min_ago,
            is_active=True
        )
        total_online = active_sessions.count()
        admin_online = active_sessions.filter(session_type='admin').count()
        whistleblower_online = active_sessions.filter(session_type='whistleblower').count()

        # ========== SECTION 2: Monthly Trends (12 months) ==========
        monthly_data = AnonymousReport.objects.filter(
            date_submitted__gte=twelve_months_ago
        ).annotate(
            month=TruncMonth('date_submitted')
        ).values('month').annotate(
            count=Count('id')
        ).order_by('month')

        monthly_resolved = AnonymousReport.objects.filter(
            status='resolved',
            last_updated__gte=twelve_months_ago
        ).annotate(
            month=TruncMonth('last_updated')
        ).values('month').annotate(
            count=Count('id')
        ).order_by('month')

        months_labels = []
        reports_per_month = []
        resolved_per_month = []

        for i in range(12):
            month_date = today - timedelta(days=30 * i)
            month_label = month_date.strftime('%b %Y')
            months_labels.insert(0, month_label)

            month_count = sum(1 for item in monthly_data
                              if item['month'].month == month_date.month and item['month'].year == month_date.year)
            reports_per_month.insert(0, month_count)

            resolved_count = sum(1 for item in monthly_resolved
                                 if item['month'].month == month_date.month and item['month'].year == month_date.year)
            resolved_per_month.insert(0, resolved_count)

        # Status distribution
        status_labels = ['New', 'Investigating', 'Pending', 'Resolved', 'Referred']
        status_counts_list = [new_reports, investigating_reports, pending_reports, resolved_reports, referred_reports]

        # Department breakdown
        department_data = AnonymousReport.objects.values('responsible_dept').annotate(
            count=Count('id')
        ).order_by('-count')[:10]
        department_labels = [item['responsible_dept'] or 'Unknown' for item in department_data]
        department_counts = [item['count'] for item in department_data]

        # Crime category distribution
        crime_category_data = AnonymousReport.objects.values('crime_category').annotate(
            count=Count('id')
        ).order_by('-count')[:6]
        crime_category_labels = [item['crime_category'] or 'Unknown' for item in crime_category_data]
        crime_category_counts = [item['count'] for item in crime_category_data]

        # ========== SECTION 3: Resolution Rate Per Auditor ==========
        auditor_performance = User.objects.filter(groups__name='Auditors').annotate(
            total_assigned=Count('assigned_anonymous_reports'),
            resolved_count=Count('assigned_anonymous_reports', filter=Q(assigned_anonymous_reports__status='resolved')),
            investigating_count=Count('assigned_anonymous_reports', filter=Q(assigned_anonymous_reports__status='investigating')),
            pending_count=Count('assigned_anonymous_reports', filter=Q(assigned_anonymous_reports__status='pending')),
        ).filter(total_assigned__gt=0).order_by('-resolved_count')

        auditor_names = []
        auditor_resolved = []
        auditor_investigating = []
        auditor_pending = []
        auditor_resolution_rates = []
        auditor_total_assigned = []
        auditor_performance_table = []

        for auditor in auditor_performance:
            name = f"{auditor.first_name} {auditor.last_name}".strip() or auditor.username
            rate = round((auditor.resolved_count / auditor.total_assigned * 100), 1) if auditor.total_assigned > 0 else 0

            auditor_names.append(name)
            auditor_resolved.append(auditor.resolved_count)
            auditor_investigating.append(auditor.investigating_count)
            auditor_pending.append(auditor.pending_count)
            auditor_resolution_rates.append(rate)
            auditor_total_assigned.append(auditor.total_assigned)

            # Overdue: assigned but past deadline (where deadline is set)
            overdue_count = AnonymousReport.objects.filter(
                assigned_agent=auditor,
                status__in=['investigating', 'pending'],
                investigation_deadline__lt=now.date(),
            ).count()

            auditor_performance_table.append({
                'name': name,
                'username': auditor.username,
                'total_assigned': auditor.total_assigned,
                'resolved': auditor.resolved_count,
                'investigating': auditor.investigating_count,
                'pending': auditor.pending_count,
                'overdue': overdue_count,
                'resolution_rate': rate,
            })

        # ========== SECTION 4: Overall Resolution Rate by Timeframe ==========
        week_start = today - timedelta(days=7)
        month_start = today.replace(day=1)
        quarter_start = today - timedelta(days=90)

        def calc_resolution_rate(start_date):
            qs = AnonymousReport.objects.filter(date_submitted__gte=start_date)
            total = qs.count()
            resolved = qs.filter(status='resolved').count()
            return round((resolved / total * 100), 1) if total > 0 else 0

        resolution_rates_by_timeframe = {
            'this_week': calc_resolution_rate(week_start),
            'this_week_label': f"{week_start.strftime('%d %b')} - {today.strftime('%d %b %Y')}",
            'this_month': calc_resolution_rate(month_start),
            'this_month_label': f"{month_start.strftime('%d %b')} - {today.strftime('%d %b %Y')}",
            'this_quarter': calc_resolution_rate(quarter_start),
            'this_quarter_label': f"{quarter_start.strftime('%d %b')} - {today.strftime('%d %b %Y')}",
            'all_time': resolution_rate,
            'all_time_label': 'All Time',
        }

        # ========== SECTION 5: Auditor Response Times ==========
        # Rewritten to use bulk queries instead of N×M nested per-assignment queries
        auditor_response_data = []
        auditors_with_assignments = User.objects.filter(
            groups__name='Auditors',
            assigned_anonymous_reports__isnull=False
        ).distinct()

        # Bulk-fetch all assignment logs in one query, keyed by report_id
        all_assignment_logs = (
            AuditLog.objects.filter(action_type='report_assigned', report_id__isnull=False)
            .values('report_id', 'timestamp', 'details')
        )
        # Map report_id -> assignment timestamp
        assign_time_by_report = {row['report_id']: row['timestamp'] for row in all_assignment_logs}

        # Bulk-fetch first auditor action per report (status change/feedback after assignment)
        first_actions = (
            AuditLog.objects.filter(
                action_type__in=['status_changed', 'feedback_submitted', 'feedback_drafted'],
                report_id__in=assign_time_by_report.keys(),
            )
            .values('report_id', 'user_id', 'timestamp')
            .order_by('report_id', 'user_id', 'timestamp')
        )
        # Map (report_id, user_id) -> earliest action timestamp
        first_action_map = {}
        for row in first_actions:
            key = (row['report_id'], row['user_id'])
            if key not in first_action_map or row['timestamp'] < first_action_map[key]:
                first_action_map[key] = row['timestamp']

        # Bulk-fetch first message per report per sender
        first_messages = (
            AuditMessage.objects.filter(report_id__in=assign_time_by_report.keys())
            .values('report_id', 'sender_id', 'timestamp')
            .order_by('report_id', 'sender_id', 'timestamp')
        )
        first_message_map = {}
        for row in first_messages:
            key = (row['report_id'], row['sender_id'])
            if key not in first_message_map or row['timestamp'] < first_message_map[key]:
                first_message_map[key] = row['timestamp']

        # Bulk-fetch first feedback per report per auditor
        first_feedbacks = (
            FeedbackHistory.objects.filter(report_id__in=assign_time_by_report.keys())
            .values('report_id', 'auditor_id', 'date_created')
            .order_by('report_id', 'auditor_id', 'date_created')
        )
        first_feedback_map = {}
        for row in first_feedbacks:
            key = (row['report_id'], row['auditor_id'])
            if key not in first_feedback_map or row['date_created'] < first_feedback_map[key]:
                first_feedback_map[key] = row['date_created']

        for auditor in auditors_with_assignments:
            # Get all report IDs assigned to this auditor
            auditor_report_ids = (
                AnonymousReport.objects.filter(assigned_agent=auditor)
                .values_list('id', flat=True)
            )

            total_response_time = timedelta()
            total_message_time = timedelta()
            total_feedback_time = timedelta()
            response_count = 0
            message_count = 0
            feedback_count = 0

            for report_id in auditor_report_ids:
                assign_time = assign_time_by_report.get(report_id)
                if not assign_time:
                    continue

                first_action_ts = first_action_map.get((report_id, auditor.id))
                if first_action_ts and first_action_ts > assign_time:
                    total_response_time += (first_action_ts - assign_time)
                    response_count += 1

                first_msg_ts = first_message_map.get((report_id, auditor.id))
                if first_msg_ts and first_msg_ts > assign_time:
                    total_message_time += (first_msg_ts - assign_time)
                    message_count += 1

                first_fb_ts = first_feedback_map.get((report_id, auditor.id))
                if first_fb_ts and first_fb_ts > assign_time:
                    total_feedback_time += (first_fb_ts - assign_time)
                    feedback_count += 1

            name = f"{auditor.first_name} {auditor.last_name}".strip() or auditor.username
            avg_response_hours = round(total_response_time.total_seconds() / 3600 / response_count, 1) if response_count > 0 else None
            avg_message_hours = round(total_message_time.total_seconds() / 3600 / message_count, 1) if message_count > 0 else None
            avg_feedback_hours = round(total_feedback_time.total_seconds() / 3600 / feedback_count, 1) if feedback_count > 0 else None

            auditor_response_data.append({
                'name': name,
                'avg_response_hours': avg_response_hours,
                'avg_message_hours': avg_message_hours,
                'avg_feedback_hours': avg_feedback_hours,
            })

        # Sort by response time (None values last)
        auditor_response_data.sort(key=lambda x: x['avg_response_hours'] if x['avg_response_hours'] is not None else 9999)

        response_chart_names = [a['name'] for a in auditor_response_data if a['avg_response_hours'] is not None]
        response_chart_hours = [a['avg_response_hours'] for a in auditor_response_data if a['avg_response_hours'] is not None]

        # ========== SECTION 7: Audit Log Analytics ==========
        # Action type distribution (last 30 days)
        action_distribution = AuditLog.objects.filter(
            timestamp__gte=now - timedelta(days=30)
        ).values('action_type').annotate(
            count=Count('id')
        ).order_by('-count')

        action_type_labels = [dict(AuditLog.ACTION_TYPES).get(item['action_type'], item['action_type']) for item in action_distribution]
        action_type_counts = [item['count'] for item in action_distribution]

        # Activity over time (last 30 days, per day)
        daily_activity = AuditLog.objects.filter(
            timestamp__gte=now - timedelta(days=30)
        ).annotate(
            day=TruncDay('timestamp')
        ).values('day').annotate(
            count=Count('id')
        ).order_by('day')

        activity_day_labels = [item['day'].strftime('%d %b') for item in daily_activity]
        activity_day_counts = [item['count'] for item in daily_activity]

        # Most active users (top 10)
        most_active_users = AuditLog.objects.filter(
            timestamp__gte=now - timedelta(days=30),
            user__isnull=False
        ).values('user__username', 'user__first_name', 'user__last_name').annotate(
            action_count=Count('id')
        ).order_by('-action_count')[:10]

        active_user_labels = [
            f"{u['user__first_name']} {u['user__last_name']}".strip() or u['user__username']
            for u in most_active_users
        ]
        active_user_counts = [u['action_count'] for u in most_active_users]

        # Peak hours (login activity by hour of day, last 30 days)
        hourly_activity = AuditLog.objects.filter(
            timestamp__gte=now - timedelta(days=30),
            action_type__in=['user_login']
        ).annotate(
            hour=ExtractHour('timestamp')
        ).values('hour').annotate(
            count=Count('id')
        ).order_by('hour')

        peak_hours_labels = [f"{item['hour']:02d}:00" for item in hourly_activity]
        peak_hours_counts = [item['count'] for item in hourly_activity]

        # Failed login attempts (last 30 days)
        failed_logins = AuditLog.objects.filter(
            timestamp__gte=now - timedelta(days=30),
            action_type='user_login',
            details__icontains='Failed'
        ).count()

        total_logins = AuditLog.objects.filter(
            timestamp__gte=now - timedelta(days=30),
            action_type='user_login'
        ).count()

        # Recent audit log entries (last 20)
        recent_logs = AuditLog.objects.select_related('user', 'report').order_by('-timestamp')[:20]
        recent_logs_data = []
        for log in recent_logs:
            recent_logs_data.append({
                'timestamp': log.timestamp.strftime('%d/%m/%Y %H:%M'),
                'user': log.user.username if log.user else 'System',
                'action': log.get_action_type_display(),
                'details': log.details[:100] + '...' if len(log.details) > 100 else log.details,
                'ip_address': log.ip_address or 'N/A',
            })

        # ========== SECTION 9: Case Aging Analysis (deadline-aware, month-based) ==========
        # Buckets aligned with the 1-6 month deadline parameters set by senior auditors.
        aging_buckets = {
            'Overdue':                   0,
            '≤ 1 month (0–30 d)':        0,
            '1–2 months (31–60 d)':      0,
            '2–3 months (61–90 d)':      0,
            '3+ months (91+ d)':         0,
            'No Deadline Set':           0,
        }

        open_reports = AnonymousReport.objects.filter(
            status__in=['new', 'investigating', 'pending']
        )

        for report in open_reports:
            if report.investigation_deadline:
                days_remaining = (report.investigation_deadline - now.date()).days
                if days_remaining < 0:
                    aging_buckets['Overdue'] += 1
                elif days_remaining <= 30:
                    aging_buckets['≤ 1 month (0–30 d)'] += 1
                elif days_remaining <= 60:
                    aging_buckets['1–2 months (31–60 d)'] += 1
                elif days_remaining <= 90:
                    aging_buckets['2–3 months (61–90 d)'] += 1
                else:
                    aging_buckets['3+ months (91+ d)'] += 1
            else:
                aging_buckets['No Deadline Set'] += 1

        aging_labels = list(aging_buckets.keys())
        aging_counts = list(aging_buckets.values())

        # ========== SECTION 10: System Health & Overview ==========
        # Users by role
        users_by_role = User.objects.values('role').annotate(
            count=Count('id')
        ).order_by('role')
        role_labels = [item['role'] for item in users_by_role]
        role_counts = [item['count'] for item in users_by_role]

        # Department workload
        dept_workload = AnonymousReport.objects.filter(
            status__in=['new', 'investigating', 'pending']
        ).values('responsible_dept').annotate(
            count=Count('id')
        ).order_by('-count')[:10]
        dept_workload_labels = [item['responsible_dept'] or 'Unknown' for item in dept_workload]
        dept_workload_counts = [item['count'] for item in dept_workload]

        # Unassigned reports
        unassigned_reports = AnonymousReport.objects.filter(assigned_agent__isnull=True).count()

        # Reports without evidence
        no_evidence_reports = AnonymousReport.objects.filter(
            Q(evidence__isnull=True) | Q(evidence='')
        ).count()

        # Anonymous vs identified
        anonymous_count = AnonymousReport.objects.filter(
            Q(reporter_name__isnull=True) | Q(reporter_name=''),
            Q(reporter_email__isnull=True) | Q(reporter_email=''),
            Q(reporter_phone__isnull=True) | Q(reporter_phone='')
        ).count()
        identified_count = total_reports - anonymous_count

        # High-priority reports — those explicitly assigned priority='high' by senior auditor
        recent_high_priority = AnonymousReport.objects.filter(
            priority='high'
        ).select_related('assigned_agent').order_by('-date_submitted')[:15]

        status_colors = {
            'investigating': '#f39c12',
            'pending': '#e74c3c',
            'resolved': '#27ae60',
            'new': '#3498db',
            'referred': '#9b59b6',
        }

        recent_reports_data = []
        for report in recent_high_priority:
            days_open = (now.date() - report.date_submitted.date()).days
            if report.investigation_deadline:
                days_remaining = (report.investigation_deadline - now.date()).days
                aging_label = f"Overdue by {abs(days_remaining)}d" if days_remaining < 0 else f"{days_remaining}d left"
            else:
                aging_label = f"{days_open}d open"
            recent_reports_data.append({
                'id': report.reference_number,
                'title': report.report_title,
                'department': report.responsible_dept,
                'status': report.get_status_display_custom(),
                'status_color': status_colors.get(report.status, '#95a5a6'),
                'priority': report.priority,
                'assigned_to': f"{report.assigned_agent.first_name} {report.assigned_agent.last_name}".strip() if report.assigned_agent else 'Unassigned',
                'days_open': days_open,
                'investigation_deadline': str(report.investigation_deadline) if report.investigation_deadline else '—',
                'aging_label': aging_label,
                'overdue': report.investigation_deadline and report.investigation_deadline < now.date(),
            })

        # All reports for Director read-only view — use values() + iterator to avoid loading full ORM objects
        _status_map = dict(AnonymousReport.STATUS_CHOICES)
        all_reports_list = []
        all_reports_qs = (
            AnonymousReport.objects
            .select_related('assigned_agent')
            .order_by('-date_submitted')
            .values(
                'reference_number', 'report_title', 'responsible_dept', 'crime_category',
                'status', 'priority', 'date_submitted', 'investigation_deadline',
                'assigned_agent__first_name', 'assigned_agent__last_name',
            )
        )
        for r in all_reports_qs.iterator(chunk_size=200):
            days_open = (now.date() - r['date_submitted'].date()).days
            if r['investigation_deadline']:
                days_remaining = (r['investigation_deadline'] - now.date()).days
                aging_str = f"Overdue {abs(days_remaining)}d" if days_remaining < 0 else f"{days_remaining}d left"
                is_overdue = days_remaining < 0
            else:
                days_remaining = None
                aging_str = f"{days_open}d open"
                is_overdue = False
            fn = r['assigned_agent__first_name'] or ''
            ln = r['assigned_agent__last_name'] or ''
            all_reports_list.append({
                'reference_number': r['reference_number'],
                'report_title': r['report_title'],
                'responsible_dept': r['responsible_dept'],
                'crime_category': r['crime_category'],
                'status': r['status'],
                'status_display': _status_map.get(r['status'], r['status']),
                'priority': r['priority'],
                'date_submitted': r['date_submitted'].strftime('%d %b %Y'),
                'investigation_deadline': str(r['investigation_deadline']) if r['investigation_deadline'] else '',
                'assigned_agent': f"{fn} {ln}".strip() or 'Unassigned',
                'aging_str': aging_str,
                'is_overdue': is_overdue,
                'days_open': days_open,
                'days_to_deadline': days_remaining,
            })

        # Total system stats
        total_users = User.objects.filter(is_active=True).count()
        total_messages = AuditMessage.objects.count()
        total_feedback = FeedbackHistory.objects.count()
        total_audit_logs = AuditLog.objects.count()

        # ========== PREPARE CONTEXT ==========
        context = {
            # Section 1: Executive Summary
            'total_reports': total_reports,
            'new_reports': new_reports,
            'investigating_reports': investigating_reports,
            'pending_reports': pending_reports,
            'resolved_reports': resolved_reports,
            'referred_reports': referred_reports,
            'resolution_rate': resolution_rate,
            'active_auditors': active_auditors,
            'total_auditors': total_auditors,
            'high_priority_count': high_priority_count,
            'avg_resolution_days': avg_resolution_days,
            'reports_change': abs(reports_change),
            'reports_change_positive': reports_change_positive,
            'total_online': total_online,
            'admin_online': admin_online,
            'whistleblower_online': whistleblower_online,

            # Section 2: Monthly Trends & Charts
            'months_labels': safe_json(months_labels),
            'reports_per_month': safe_json(reports_per_month),
            'resolved_per_month': safe_json(resolved_per_month),
            'status_labels': safe_json(status_labels),
            'status_counts': safe_json(status_counts_list),
            'department_labels': safe_json(department_labels),
            'department_counts': safe_json(department_counts),
            'crime_category_labels': safe_json(crime_category_labels),
            'crime_category_counts': safe_json(crime_category_counts),

            # Section 3: Auditor Resolution Rates
            'auditor_names': safe_json(auditor_names),
            'auditor_resolved': safe_json(auditor_resolved),
            'auditor_investigating': safe_json(auditor_investigating),
            'auditor_pending': safe_json(auditor_pending),
            'auditor_resolution_rates': safe_json(auditor_resolution_rates),
            'auditor_total_assigned': safe_json(auditor_total_assigned),
            'auditor_performance_table': auditor_performance_table,

            # Section 4: Overall Resolution Rate by Timeframe
            'resolution_rates_by_timeframe': resolution_rates_by_timeframe,

            # Section 5: Auditor Response Times
            'auditor_response_data': auditor_response_data,
            'response_chart_names': safe_json(response_chart_names),
            'response_chart_hours': safe_json(response_chart_hours),

            # Section 7: Audit Log Analytics
            'action_type_labels': safe_json(action_type_labels),
            'action_type_counts': safe_json(action_type_counts),
            'activity_day_labels': safe_json(activity_day_labels),
            'activity_day_counts': safe_json(activity_day_counts),
            'active_user_labels': safe_json(active_user_labels),
            'active_user_counts': safe_json(active_user_counts),
            'peak_hours_labels': safe_json(peak_hours_labels),
            'peak_hours_counts': safe_json(peak_hours_counts),
            'failed_logins': failed_logins,
            'total_logins': total_logins,
            'recent_logs_data': recent_logs_data,

            # Section 9: Case Aging
            'aging_labels': safe_json(aging_labels),
            'aging_counts': safe_json(aging_counts),

            # Section 10: System Health
            'role_labels': safe_json(role_labels),
            'role_counts': safe_json(role_counts),
            'dept_workload_labels': safe_json(dept_workload_labels),
            'dept_workload_counts': safe_json(dept_workload_counts),
            'unassigned_reports': unassigned_reports,
            'no_evidence_reports': no_evidence_reports,
            'anonymous_count': anonymous_count,
            'identified_count': identified_count,
            'recent_reports': recent_reports_data,
            'all_reports_list': all_reports_list,
            'total_users': total_users,
            'total_messages': total_messages,
            'total_feedback': total_feedback,
            'total_audit_logs': total_audit_logs,

            'current_user': request.user,
        }

        return render(request, 'audit/director_dashboard.html', context)

    except Exception as e:
        logger.error(f"Error loading director dashboard: {str(e)}")
        messages.error(request, "An error occurred loading the director dashboard.")
        return redirect('/admin/')


@login_required
@director_required
def director_traffic_api(request):
    """AJAX endpoint for real-time traffic data refresh."""
    try:
        five_min_ago = timezone.now() - timedelta(minutes=5)
        active_sessions = ActiveSession.objects.filter(
            last_activity__gte=five_min_ago,
            is_active=True
        )

        total_online = active_sessions.count()
        admin_online = active_sessions.filter(session_type='admin').count()
        whistleblower_online = active_sessions.filter(session_type='whistleblower').count()

        # Active pages
        active_pages = active_sessions.values('page_url').annotate(
            count=Count('id')
        ).order_by('-count')[:10]

        # Active admin users
        admin_users = active_sessions.filter(
            session_type='admin',
            user__isnull=False
        ).select_related('user').values_list(
            'user__first_name', 'user__last_name', 'user__username', 'page_url', 'last_activity'
        )

        admin_list = []
        for first, last, username, page, last_act in admin_users:
            name = f"{first} {last}".strip() or username
            admin_list.append({
                'name': name,
                'page': page,
                'last_activity': last_act.strftime('%H:%M:%S'),
            })

        return JsonResponse({
            'total_online': total_online,
            'admin_online': admin_online,
            'whistleblower_online': whistleblower_online,
            'active_pages': list(active_pages),
            'admin_users': admin_list,
        })

    except Exception as e:
        logger.error(f"Error in director_traffic_api: {str(e)}")
        return JsonResponse({'error': 'An unexpected error occurred'}, status=500)


@login_required
@director_required
def director_dashboard_api(request):
    """AJAX endpoint for live dashboard data refresh (hot-reload).
    Returns all key metrics so the dashboard can update without page reload."""
    try:
        # Serve from cache when available (30 s) — this endpoint is polled
        # every few seconds; caching eliminates redundant DB round-trips.
        cached = cache.get('director:dashboard_api')
        if cached is not None:
            return JsonResponse(cached)

        from django.db.models import Avg

        today = timezone.now().date()
        now = timezone.now()
        seven_days_ago = now - timedelta(days=7)

        # Core status counts
        total_reports = AnonymousReport.objects.count()
        sc = AnonymousReport.objects.aggregate(
            new=Count('pk', filter=Q(status='new')),
            investigating=Count('pk', filter=Q(status='investigating')),
            pending=Count('pk', filter=Q(status='pending')),
            resolved=Count('pk', filter=Q(status='resolved')),
            referred=Count('pk', filter=Q(status='referred'))
        )
        new_reports = sc['new'] or 0
        investigating_reports = sc['investigating'] or 0
        pending_reports = sc['pending'] or 0
        resolved_reports = sc['resolved'] or 0

        resolution_rate = round((resolved_reports / total_reports * 100), 1) if total_reports > 0 else 0

        # Active auditors
        active_auditors = User.objects.filter(
            groups__name='Auditors',
            assigned_anonymous_reports__isnull=False
        ).distinct().count()
        total_auditors = User.objects.filter(groups__name='Auditors').count()

        # High priority
        high_priority_count = AnonymousReport.objects.filter(
            status__in=['investigating', 'pending'],
            date_submitted__lt=seven_days_ago
        ).count()

        # Avg resolution time
        resolved_with_dates = AnonymousReport.objects.filter(
            status='resolved', date_submitted__isnull=False
        ).annotate(days_to_resolve=F('last_updated') - F('date_submitted'))
        if resolved_with_dates.exists():
            avg_days = resolved_with_dates.aggregate(avg=Avg('days_to_resolve'))['avg']
            avg_resolution_days = round(avg_days.days) if avg_days else 0
        else:
            avg_resolution_days = 0

        # Month-over-month change
        current_month_reports = AnonymousReport.objects.filter(
            date_submitted__gte=today.replace(day=1)
        ).count()
        last_month_start = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
        last_month_end = today.replace(day=1) - timedelta(days=1)
        last_month_reports = AnonymousReport.objects.filter(
            date_submitted__range=[last_month_start, last_month_end]
        ).count()
        reports_change = round(((current_month_reports - last_month_reports) / last_month_reports * 100), 1) if last_month_reports > 0 else 0

        # Online counts
        five_min_ago = now - timedelta(minutes=5)
        active_sessions = ActiveSession.objects.filter(
            last_activity__gte=five_min_ago, is_active=True
        )
        total_online = active_sessions.count()

        # Resolution rates by timeframe
        week_start = today - timedelta(days=7)
        month_start = today.replace(day=1)
        quarter_start = today - timedelta(days=90)

        def calc_rate(start_date):
            qs = AnonymousReport.objects.filter(date_submitted__gte=start_date)
            total = qs.count()
            resolved = qs.filter(status='resolved').count()
            return round((resolved / total * 100), 1) if total > 0 else 0

        # Real date labels for timeframes
        resolution_rates = {
            'this_week': calc_rate(week_start),
            'this_week_label': f"{week_start.strftime('%d %b')} - {today.strftime('%d %b %Y')}",
            'this_month': calc_rate(month_start),
            'this_month_label': f"{month_start.strftime('%d %b')} - {today.strftime('%d %b %Y')}",
            'this_quarter': calc_rate(quarter_start),
            'this_quarter_label': f"{quarter_start.strftime('%d %b')} - {today.strftime('%d %b %Y')}",
            'all_time': resolution_rate,
            'all_time_label': 'All Time',
        }

        # System health
        total_users = User.objects.filter(is_active=True).count()
        total_messages = AuditMessage.objects.count()
        total_feedback = FeedbackHistory.objects.count()
        unassigned_reports = AnonymousReport.objects.filter(assigned_agent__isnull=True).count()
        no_evidence_reports = AnonymousReport.objects.filter(
            Q(evidence__isnull=True) | Q(evidence='')
        ).count()

        data = {
            'total_reports': total_reports,
            'new_reports': new_reports,
            'investigating_reports': investigating_reports,
            'pending_reports': pending_reports,
            'resolved_reports': resolved_reports,
            'resolution_rate': resolution_rate,
            'active_auditors': active_auditors,
            'total_auditors': total_auditors,
            'high_priority_count': high_priority_count,
            'avg_resolution_days': avg_resolution_days,
            'reports_change': abs(reports_change),
            'reports_change_positive': reports_change >= 0,
            'total_online': total_online,
            'resolution_rates': resolution_rates,
            'total_users': total_users,
            'total_messages': total_messages,
            'total_feedback': total_feedback,
            'unassigned_reports': unassigned_reports,
            'no_evidence_reports': no_evidence_reports,
        }
        cache.set('director:dashboard_api', data, 30)
        return JsonResponse(data)

    except Exception as e:
        logger.error(f"Error in director_dashboard_api: {str(e)}")
        return JsonResponse({'error': 'An unexpected error occurred'}, status=500)


# =============================================================================
# DIRECTOR — READ-ONLY REPORT DETAIL
# =============================================================================

@login_required
@director_required
def director_report_detail(request, reference_number):
    """
    Read-only report detail for Directors.
    Returns full report data as JSON. Directors cannot alter anything.
    """
    try:
        report = AnonymousReport.objects.select_related('assigned_agent').get(
            reference_number=reference_number
        )

        # Audit trail (system events — NOT auditor/senior messages)
        audit_trail = list(
            AuditLog.objects.filter(report=report)
            .select_related('user')
            .order_by('-timestamp')
            .values('timestamp', 'action_type', 'details', 'user__username',
                    'user__first_name', 'user__last_name', 'ip_address')[:30]
        )
        for entry in audit_trail:
            if entry.get('timestamp'):
                entry['timestamp'] = entry['timestamp'].strftime('%d %b %Y %H:%M')
            fn = entry.pop('user__first_name', '') or ''
            ln = entry.pop('user__last_name', '') or ''
            entry['user'] = (f"{fn} {ln}".strip()) or entry.get('user__username') or 'System'
            entry['action'] = dict(AuditLog.ACTION_TYPES).get(
                entry.get('action_type', ''), entry.get('action_type', ''))

        # Feedback history (submitted feedback to whistleblower)
        feedback_qs = FeedbackHistory.objects.filter(
            report=report, status='submitted'
        ).select_related('auditor').order_by('-date_submitted')
        feedback_history = [
            {
                'date': fb.date_submitted.strftime('%d %b %Y %H:%M') if fb.date_submitted else '—',
                'auditor': f"{fb.auditor.first_name} {fb.auditor.last_name}".strip() or fb.auditor.username,
                'notes': fb.feedback_notes,
            }
            for fb in feedback_qs
        ]

        now = timezone.now()
        is_overdue = bool(
            report.investigation_deadline and report.investigation_deadline < now.date()
        )

        property_damaged_display = dict([('yes', 'Yes'), ('no', 'No')]).get(
            report.property_damaged, report.property_damaged or '—'
        )

        data = {
            # --- Identifiers ---
            'reference_number': report.reference_number,
            'date_submitted': report.date_submitted.strftime('%d %b %Y %H:%M'),
            'last_updated': report.last_updated.strftime('%d %b %Y %H:%M'),
            'days_open': (now.date() - report.date_submitted.date()).days,

            # --- Classification ---
            'report_title': report.report_title,
            'responsible_dept': report.responsible_dept,
            'crime_category': report.crime_category,
            'specify_other': report.specify_other or '',
            'status': report.status,
            'status_display': report.get_status_display_custom(),
            'priority': report.priority,

            # --- Incident Details ---
            'what_happened': report.what_happened or '—',
            'where_committed': report.where_committed or '—',
            'who_involved': report.who_involved or '—',
            'when_committed': str(report.when_committed) if report.when_committed else '—',
            'amount_involved': report.amount_involved or '—',
            'property_damaged': property_damaged_display,

            # --- Reporter (optional, may be anonymous) ---
            'reporter_name': report.reporter_name or '',
            'reporter_email': report.reporter_email or '',
            'reporter_phone': report.reporter_phone or '',

            # --- Evidence ---
            'has_evidence': bool(report.evidence),
            'evidence_filename': report.evidence.name.split('/')[-1] if report.evidence else '',

            # --- Investigation ---
            'assigned_agent': (
                f"{report.assigned_agent.first_name} {report.assigned_agent.last_name}".strip()
                if report.assigned_agent else '—'
            ),
            'assigned_at': report.assigned_at.strftime('%d %b %Y %H:%M') if report.assigned_at else '—',
            'investigation_deadline': str(report.investigation_deadline) if report.investigation_deadline else '—',
            'is_overdue': is_overdue,

            # --- Auditor notes ---
            'audit_notes': report.audit_notes or '',
            'feedback_notes': report.feedback_notes or '',

            # --- Feedback history (submitted to whistleblower) ---
            'feedback_history': feedback_history,

            # --- Audit trail (system log) ---
            'audit_trail': audit_trail,
        }
        return JsonResponse({'success': True, 'data': data})
    except AnonymousReport.DoesNotExist:
        return JsonResponse({'error': 'Report not found'}, status=404)
    except Exception as e:
        logger.error(f"director_report_detail error: {str(e)}")
        return JsonResponse({'error': 'An unexpected error occurred'}, status=500)


# =============================================================================
# GOD'S EYE — SYSTEM INTELLIGENCE HUB
# =============================================================================

def gods_eye_required(view_func):
    """Restrict access to Admin role / superusers only."""
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('login')
        role = getattr(request.user, 'role', None)
        if not (request.user.is_superuser or role == 'Admin'):
            return HttpResponseForbidden('Access denied. God\'s Eye is restricted to system administrators.')
        return view_func(request, *args, **kwargs)
    wrapper.__name__ = view_func.__name__
    return wrapper


@login_required
@gods_eye_required
def gods_eye_dashboard(request):
    """
    God's Eye — comprehensive system intelligence hub.
    Live sessions, API performance, audit logs, security events,
    traffic analysis, and system health — all in one place.
    """
    from django.db.models import Avg, Max, Count as DCount
    from .models import APICallLog

    now = timezone.now()
    five_min_ago          = now - timedelta(minutes=5)
    one_hour_ago          = now - timedelta(hours=1)
    twenty_four_hours_ago = now - timedelta(hours=24)
    seven_days_ago        = now - timedelta(days=7)

    # ── LIVE SESSIONS ──────────────────────────────────────────────────────────
    active_sessions_qs   = ActiveSession.objects.filter(
        last_activity__gte=five_min_ago, is_active=True
    ).select_related('user').order_by('-last_activity')

    total_active         = active_sessions_qs.count()
    admin_sessions_count = active_sessions_qs.filter(session_type='admin').count()
    anon_sessions_count  = active_sessions_qs.filter(session_type='whistleblower').count()

    # ── API PERFORMANCE ────────────────────────────────────────────────────────
    api_calls_1hr  = APICallLog.objects.filter(timestamp__gte=one_hour_ago).count()
    api_calls_24hr = APICallLog.objects.filter(timestamp__gte=twenty_four_hours_ago).count()

    api_stats = APICallLog.objects.filter(timestamp__gte=twenty_four_hours_ago).aggregate(
        avg_time=Avg('response_time_ms'),
        max_time=Max('response_time_ms'),
    )
    avg_response_time = round(api_stats['avg_time'] or 0, 1)
    max_response_time = round(api_stats['max_time'] or 0, 1)

    top_endpoints = list(
        APICallLog.objects.filter(timestamp__gte=twenty_four_hours_ago)
        .values('path')
        .annotate(call_count=DCount('id'), avg_time=Avg('response_time_ms'))
        .order_by('-call_count')[:10]
    )

    recent_api_calls = list(
        APICallLog.objects.select_related('user')
        .order_by('-timestamp')[:50]
        .values('method', 'path', 'status_code', 'response_time_ms',
                'ip_address', 'user__username', 'is_ajax', 'timestamp')
    )
    for row in recent_api_calls:
        if row.get('timestamp'):
            row['timestamp'] = row['timestamp'].strftime('%H:%M:%S')

    # ── AUDIT LOGS ─────────────────────────────────────────────────────────────
    audit_logs       = AuditLog.objects.select_related('user', 'report').order_by('-timestamp')[:100]
    audit_logs_today = AuditLog.objects.filter(timestamp__date=now.date()).count()
    total_audit_logs = AuditLog.objects.count()

    audit_action_counts = list(
        AuditLog.objects.filter(timestamp__gte=twenty_four_hours_ago)
        .values('action_type')
        .annotate(cnt=DCount('id'))
        .order_by('-cnt')
    )

    # ── SECURITY EVENTS ────────────────────────────────────────────────────────
    failed_logins_24hr = AuditLog.objects.filter(
        timestamp__gte=twenty_four_hours_ago,
        action_type='user_login',
        details__icontains='failed',
    ).count()

    failed_logins_7d = AuditLog.objects.filter(
        timestamp__gte=seven_days_ago,
        action_type='user_login',
        details__icontains='failed',
    ).count()

    failed_login_events = AuditLog.objects.filter(
        action_type='user_login',
        details__icontains='failed',
    ).order_by('-timestamp')[:30]

    # IPs with 3+ failed logins in 24 h — suspicious
    suspicious_ips = list(
        AuditLog.objects.filter(
            timestamp__gte=twenty_four_hours_ago,
            action_type='user_login',
            details__icontains='failed',
            ip_address__isnull=False,
        )
        .values('ip_address')
        .annotate(attempts=DCount('id'))
        .filter(attempts__gte=3)
        .order_by('-attempts')
    )

    # ── TRAFFIC OVERVIEW ───────────────────────────────────────────────────────
    top_pages = list(
        ActiveSession.objects.filter(started_at__gte=twenty_four_hours_ago)
        .exclude(page_url='')
        .values('page_url')
        .annotate(visits=DCount('id'))
        .order_by('-visits')[:10]
    )

    hourly_raw = (
        AuditLog.objects.filter(timestamp__gte=twenty_four_hours_ago)
        .annotate(hour=TruncHour('timestamp'))
        .values('hour')
        .annotate(count=DCount('id'))
        .order_by('hour')
    )
    hourly_labels = [r['hour'].strftime('%H:%M') for r in hourly_raw]
    hourly_values = [r['count'] for r in hourly_raw]

    # ── SYSTEM HEALTH ──────────────────────────────────────────────────────────
    total_reports      = AnonymousReport.objects.count()
    new_reports        = AnonymousReport.objects.filter(status='new').count()
    investigating      = AnonymousReport.objects.filter(status='investigating').count()
    resolved_reports   = AnonymousReport.objects.filter(status='resolved').count()
    unassigned_reports = AnonymousReport.objects.filter(assigned_agent__isnull=True).count()
    total_users        = User.objects.filter(is_active=True).count()
    total_api_calls    = APICallLog.objects.count()
    total_messages_cnt = AuditMessage.objects.count()

    context = {
        'active_sessions':          active_sessions_qs,
        'total_active':             total_active,
        'admin_sessions_count':     admin_sessions_count,
        'anon_sessions_count':      anon_sessions_count,
        'api_calls_1hr':            api_calls_1hr,
        'api_calls_24hr':           api_calls_24hr,
        'avg_response_time':        avg_response_time,
        'max_response_time':        max_response_time,
        'top_endpoints':            top_endpoints,
        'recent_api_calls_json':    safe_json(recent_api_calls),
        'audit_logs':               audit_logs,
        'audit_logs_today':         audit_logs_today,
        'total_audit_logs':         total_audit_logs,
        'audit_action_counts_json': safe_json(audit_action_counts),
        'failed_logins_24hr':       failed_logins_24hr,
        'failed_logins_7d':         failed_logins_7d,
        'failed_login_events':      failed_login_events,
        'suspicious_ips':           suspicious_ips,
        'top_pages':                top_pages,
        'hourly_labels_json':       safe_json(hourly_labels),
        'hourly_values_json':       safe_json(hourly_values),
        'total_reports':            total_reports,
        'new_reports':              new_reports,
        'investigating':            investigating,
        'resolved_reports':         resolved_reports,
        'unassigned_reports':       unassigned_reports,
        'total_users':              total_users,
        'total_api_calls':          total_api_calls,
        'total_messages_cnt':       total_messages_cnt,
        'last_refresh':             now.strftime('%Y-%m-%d %H:%M:%S'),
    }
    return render(request, 'audit/gods_eye.html', context)


@login_required
@gods_eye_required
def gods_eye_api(request):
    """Real-time JSON refresh endpoint for the God's Eye dashboard."""
    from django.db.models import Avg, Count as DCount
    from .models import APICallLog

    now = timezone.now()
    five_min_ago          = now - timedelta(minutes=5)
    one_hour_ago          = now - timedelta(hours=1)
    twenty_four_hours_ago = now - timedelta(hours=24)

    active_qs    = ActiveSession.objects.filter(last_activity__gte=five_min_ago, is_active=True)
    total_active = active_qs.count()

    sessions_data = list(
        active_qs.values('ip_address', 'session_type', 'page_url',
                         'last_activity', 'user_agent', 'user__username')
        .order_by('-last_activity')[:20]
    )
    for s in sessions_data:
        if s.get('last_activity'):
            s['last_activity'] = s['last_activity'].strftime('%H:%M:%S')

    api_calls_1hr = APICallLog.objects.filter(timestamp__gte=one_hour_ago).count()
    avg_ms        = round(
        APICallLog.objects.filter(timestamp__gte=one_hour_ago)
        .aggregate(avg=Avg('response_time_ms'))['avg'] or 0, 1
    )

    failed_logins_24hr = AuditLog.objects.filter(
        timestamp__gte=twenty_four_hours_ago,
        action_type='user_login',
        details__icontains='failed',
    ).count()

    audit_today = AuditLog.objects.filter(timestamp__date=now.date()).count()

    recent = list(
        APICallLog.objects.order_by('-timestamp')[:10]
        .values('method', 'path', 'status_code', 'response_time_ms', 'ip_address', 'timestamp')
    )
    for r in recent:
        if r.get('timestamp'):
            r['timestamp'] = r['timestamp'].strftime('%H:%M:%S')

    return JsonResponse({
        'total_active':       total_active,
        'admin_count':        active_qs.filter(session_type='admin').count(),
        'anon_count':         active_qs.filter(session_type='whistleblower').count(),
        'api_calls_1hr':      api_calls_1hr,
        'avg_response_ms':    avg_ms,
        'failed_logins_24hr': failed_logins_24hr,
        'audit_today':        audit_today,
        'sessions':           sessions_data,
        'recent_api_calls':   recent,
        'timestamp':          now.strftime('%Y-%m-%d %H:%M:%S'),
    })


@login_required
@require_http_methods(["POST"])
def set_dark_mode(request):
    """Save the current user's dark mode preference to their account."""
    try:
        data = json.loads(request.body)
        enabled = bool(data.get('dark_mode', False))
        request.user.dark_mode = enabled
        request.user.save(update_fields=['dark_mode'])
        return JsonResponse({'success': True, 'dark_mode': enabled})
    except Exception as e:
        logger.error(f"Error setting dark mode: {str(e)}")
        return JsonResponse({'success': False, 'error': 'An unexpected error occurred'}, status=400)