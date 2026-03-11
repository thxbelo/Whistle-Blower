from django.apps import AppConfig


class WhistleblowAppConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'whistleblow_app'

    def ready(self):
        """
        Import signals when the app is ready
        This ensures all signals are registered and will capture events
        """
        import whistleblow_app.signals
        whistleblow_app.signals.init_signals()
