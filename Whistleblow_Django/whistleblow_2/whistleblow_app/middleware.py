"""
Middleware for IP address logging for admin users.

This middleware captures IP addresses from requests made by admin users
and stores them in audit logs for security tracking.

Features:
- Supports reverse proxy deployments (X-Forwarded-For)
- Prevents IP spoofing by validating proxy headers
- Only tracks admin/staff users (NOT whistleblowers)
- Logs sensitive actions: view report, status changes, etc.
"""

from django.utils.deprecation import MiddlewareMixin
from django.utils import timezone
from datetime import timedelta
from .models import AuditLog, ActiveSession
import logging

logger = logging.getLogger(__name__)


class IPLoggingMiddleware(MiddlewareMixin):
    """
    Middleware to log IP addresses for admin users on sensitive actions.

    This middleware does NOT track whistleblowers - only admin/staff users.
    """

    # Paths that should trigger IP logging for admin users
    SENSITIVE_PATHS = [
        '/get-report-details/',
        '/update-report-status/',
        '/approve-report/',
        '/redo-report/',
        '/reassign-report/',
        '/assign-auditor/',
        '/assign-report-ajax/',
        '/flag-report/',
        '/resolve-report/',
        '/admin/',  # Django admin
    ]

    # Trusted proxy IPs — read from environment variable in production
    # Set TRUSTED_PROXY_IPS=10.0.0.1,10.0.0.2 in .env for your load balancer IPs
    _proxy_env = __import__('os').environ.get('TRUSTED_PROXY_IPS', '127.0.0.1,localhost')
    TRUSTED_PROXIES = [ip.strip() for ip in _proxy_env.split(',') if ip.strip()]

    def process_request(self, request):
        """
        Process incoming request and capture IP for admin users.
        """
        # Skip if user is not authenticated
        if not request.user.is_authenticated:
            return None

        # IMPORTANT: Only track admin/staff users, NOT regular users/whistleblowers
        if not (request.user.is_staff or request.user.is_superuser):
            return None

        # Check if this is a sensitive path
        if not any(request.path.startswith(path) for path in self.SENSITIVE_PATHS):
            return None

        # Get the real IP address
        ip_address = self.get_client_ip(request)
        user_agent = request.META.get('HTTP_USER_AGENT', '')

        # Store IP and user agent in request for later use
        request.client_ip = ip_address
        request.client_user_agent = user_agent

        return None

    def get_client_ip(self, request):
        """
        Extract the real client IP address from the request.

        Handles reverse proxy scenarios with X-Forwarded-For header
        while preventing IP spoofing.
        """
        # Get X-Forwarded-For header (used by reverse proxies)
        x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')

        if x_forwarded_for:
            # X-Forwarded-For can contain multiple IPs: "client, proxy1, proxy2"
            # The first IP is typically the real client IP
            ip_chain = [ip.strip() for ip in x_forwarded_for.split(',')]

            # Get the direct connection IP (the proxy that connected to us)
            direct_ip = request.META.get('REMOTE_ADDR')

            # Only trust X-Forwarded-For if the direct connection is from a trusted proxy
            if direct_ip in self.TRUSTED_PROXIES:
                # Return the first IP in the chain (the original client)
                return ip_chain[0]
            else:
                # If not from a trusted proxy, ignore X-Forwarded-For to prevent spoofing
                logger.warning(
                    f"Untrusted X-Forwarded-For header from {direct_ip}. "
                    f"Ignoring and using direct IP instead."
                )
                return direct_ip

        # No X-Forwarded-For header, use the direct connection IP
        return request.META.get('REMOTE_ADDR')

    @staticmethod
    def log_action_with_ip(user, action_type, details, ip_address, user_agent, report=None):
        """
        Create an audit log entry with IP address and user agent.

        This is a static method that can be called from views to explicitly
        log actions with IP information.

        Args:
            user: The User object performing the action
            action_type: One of the ACTION_TYPES from AuditLog model
            details: Text description of the action
            ip_address: IP address of the user
            user_agent: Browser/OS user agent string
            report: Optional AnonymousReport object if action is report-related
        """
        try:
            AuditLog.objects.create(
                user=user,
                action_type=action_type,
                details=details,
                ip_address=ip_address,
                user_agent=user_agent,
                report=report
            )
        except Exception as e:
            logger.error(f"Failed to create audit log: {str(e)}")


class SessionTrackingMiddleware(MiddlewareMixin):
    """
    Middleware to track active sessions for real-time traffic monitoring.
    Tracks both authenticated admin users and anonymous whistleblowers.
    """

    # Paths that indicate static/non-page requests (skip tracking)
    SKIP_PATHS = [
        '/static/',
        '/media/',
        '/favicon.ico',
    ]

    # Session timeout in minutes
    SESSION_TIMEOUT_MINUTES = 5

    def process_request(self, request):
        """Track the current session/request for real-time monitoring."""
        try:
            # Skip static files
            if any(request.path.startswith(p) for p in self.SKIP_PATHS):
                return None

            # Skip AJAX/API requests — only track full page views
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return None
            if request.headers.get('Accept', '').startswith('application/json'):
                return None

            # Ensure session exists
            if not request.session.session_key:
                request.session.create()

            session_key = request.session.session_key
            if not session_key:
                return None

            # Determine session type
            if request.user.is_authenticated and (
                request.user.is_staff or request.user.is_superuser or
                hasattr(request.user, 'role')
            ):
                session_type = 'admin'
                user = request.user
            else:
                session_type = 'whistleblower'
                user = None

            # Get IP address
            ip_middleware = IPLoggingMiddleware(lambda r: None)
            ip_address = ip_middleware.get_client_ip(request)
            user_agent = request.META.get('HTTP_USER_AGENT', '')

            # Update or create session record
            ActiveSession.objects.update_or_create(
                session_key=session_key,
                defaults={
                    'user': user,
                    'session_type': session_type,
                    'ip_address': ip_address,
                    'user_agent': user_agent[:500] if user_agent else '',
                    'page_url': request.path[:500],
                    'is_active': True,
                    'last_activity': timezone.now(),
                }
            )

            # Cleanup: mark old sessions as inactive (older than timeout)
            timeout_threshold = timezone.now() - timedelta(
                minutes=self.SESSION_TIMEOUT_MINUTES
            )
            ActiveSession.objects.filter(
                last_activity__lt=timeout_threshold,
                is_active=True
            ).update(is_active=False)

        except Exception as e:
            # Never let tracking middleware break the request
            logger.debug(f"Session tracking error: {str(e)}")

        return None


class PerformanceMonitoringMiddleware(MiddlewareMixin):
    """
    Record every API/AJAX call with its response time into APICallLog.
    Feeds the God's Eye real-time performance panel.
    """

    SKIP_PATHS = ['/static/', '/media/', '/favicon.ico']

    # Paths worth tracking (API endpoints + full page views for traffic)
    TRACKED_PATHS = [
        '/get-report-details/', '/assign-auditor/', '/assign-report-ajax/',
        '/get-auditors-list/', '/update-report-status/', '/resolve-report/',
        '/flag-report/', '/submit-feedback/', '/get-draft-feedback/',
        '/approve-report/', '/redo-report/', '/reassign-report/',
        '/send-message/', '/get-messages/', '/filter-reports-ajax/',
        '/assigned-data-api/', '/director/traffic-api/', '/director/dashboard-api/',
        '/get-notifications/', '/gods-eye/', '/analytics/', '/director/',
        '/admin_dash/', '/assigned/', '/report_anon/',
    ]

    def process_request(self, request):
        import time
        if not any(request.path.startswith(p) for p in self.SKIP_PATHS):
            request._perf_start = time.time()
        return None

    def process_response(self, request, response):
        import time
        import random
        try:
            if any(request.path.startswith(p) for p in self.SKIP_PATHS):
                return response

            is_tracked = any(request.path.startswith(p) for p in self.TRACKED_PATHS)
            is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

            if not (is_tracked or is_ajax):
                return response

            elapsed = None
            if hasattr(request, '_perf_start'):
                elapsed = round((time.time() - request._perf_start) * 1000, 2)

            ip_helper = IPLoggingMiddleware(lambda r: None)
            ip = ip_helper.get_client_ip(request)

            user = request.user if hasattr(request, 'user') and request.user.is_authenticated else None

            from .models import APICallLog
            APICallLog.objects.create(
                method=request.method,
                path=request.path[:500],
                status_code=response.status_code,
                response_time_ms=elapsed,
                ip_address=ip,
                user_agent=request.META.get('HTTP_USER_AGENT', '')[:500],
                user=user,
                is_ajax=is_ajax,
            )

            # Purge logs older than 30 days on ~1% of requests to prevent unbounded growth
            if random.random() < 0.01:
                from django.utils import timezone
                from datetime import timedelta
                cutoff = timezone.now() - timedelta(days=30)
                APICallLog.objects.filter(timestamp__lt=cutoff).delete()

        except Exception as e:
            logger.debug(f"PerformanceMonitoringMiddleware error: {str(e)}")

        return response
