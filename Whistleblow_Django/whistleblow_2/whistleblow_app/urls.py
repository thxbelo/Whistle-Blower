from django.urls import path
from .views import *
from . import views

urlpatterns = [
    path("", home, name="home"),
    path("login/", login, name="login"),
    path("admin_dash/", AdminDash, name="admin_dash"),
    path("audit_agent/", auditAgent, name="audit_agent"),
    path("assigned/", assigned, name="assigned"),
    path("report_anon/", reportAnon, name="report_anon"),
    
    # API endpoints (without api/ prefix to match your JavaScript)
    path("get-report-details/", get_report_details, name="get_report_details"),
    path("assign-auditor/", assign_auditor, name="assign_auditor"),
    path("assign-report-ajax/", assign_report_ajax, name="assign_report_ajax"),
    path("get-auditors-list/", get_auditors_list, name="get_auditors_list"),
    path("update-report-status/", update_report_status, name="update_report_status"),
    path("resolve-report/", resolve_report, name="resolve_report"),
    path("flag-report/", flag_report, name="flag_report"),
    path("submit-feedback/", submit_feedback, name="submit_feedback"),
    path("get-draft-feedback/", get_draft_feedback, name="get_draft_feedback"),
    path('logout/', views.logout, name='logout'),
    path('activity-ping/', views.activity_ping, name='activity_ping'),
    path('approve-report/', views.approve_report, name='approve_report'),
    path('redo-report/', views.redo_report, name='redo_report'),
    path('reassign-report/', views.reassign_report, name='reassign_report'),

    # Messaging endpoints
    path('send-message/', views.send_message, name='send_message'),
    path('get-messages/<str:report_id>/', views.get_messages, name='get_messages'),
    path('get-unread-message-count/', views.get_unread_message_count, name='get_unread_message_count'),

    # Feedback history endpoint
    path('get-feedback-history/<str:report_id>/', views.get_feedback_history, name='get_feedback_history'),

    # Action comments endpoint
    path('get-action-comments/<str:report_id>/', views.get_action_comments, name='get_action_comments'),

    # AJAX filtering endpoints
    path('filter-reports-ajax/', views.filter_reports_ajax, name='filter_reports_ajax'),
    path('assigned-data-api/', views.assigned_data_api, name='assigned_data_api'),

    # Analytics dashboard
    path('analytics/', views.analytics_dashboard, name='analytics_dashboard'),

    # Director dashboard
    path('director/', views.director_dashboard, name='director_dashboard'),
    path('director/traffic-api/', views.director_traffic_api, name='director_traffic_api'),
    path('director/dashboard-api/', views.director_dashboard_api, name='director_dashboard_api'),

    # Notifications endpoint
    path('get-notifications/', views.get_notifications, name='get_notifications'),

    # God's Eye — System Intelligence Hub (Admin only)
    path('gods-eye/', views.gods_eye_dashboard, name='gods_eye_dashboard'),
    path('gods-eye/api/', views.gods_eye_api, name='gods_eye_api'),

    # Director — read-only report detail
    path('director/report-detail/<str:reference_number>/', views.director_report_detail, name='director_report_detail'),

    # User preference — dark mode
    path('set-dark-mode/', views.set_dark_mode, name='set_dark_mode'),
]
