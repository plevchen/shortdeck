from pathlib import Path
from tempfile import TemporaryDirectory
from django.test import override_settings
from django.test.runner import DiscoverRunner


class IsolatedDataRunner(DiscoverRunner):
    def run_tests(self, *args, **kwargs):
        with TemporaryDirectory(prefix='poker-test-') as temp:
            with override_settings(HISTORY_CSV_ROOT=Path(temp) / 'game_history'):
                return super().run_tests(*args, **kwargs)
