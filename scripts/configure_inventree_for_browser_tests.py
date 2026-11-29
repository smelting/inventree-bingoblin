"""Run inside `manage.py shell` (a read-only command, so InvenTree skips its user-profile signal): idempotently creates the admin login, enables URL and UI plugin integration, and activates scan-import."""

import os

from common.models import InvenTreeSetting
from django.contrib.auth import get_user_model
from plugin.models import PluginConfig
from users.models import UserProfile

SCAN_IMPORT_PLUGIN_SLUG = 'scan-import'

admin_username = os.environ['BROWSER_TEST_ADMIN_USERNAME']
admin_user, _ = get_user_model().objects.get_or_create(
    username=admin_username, defaults={'email': f'{admin_username}@example.invalid'}
)
admin_user.is_staff = True
admin_user.is_superuser = True
admin_user.is_active = True
admin_user.set_password(os.environ['BROWSER_TEST_ADMIN_PASSWORD'])
admin_user.save()
UserProfile.objects.get_or_create(user=admin_user)

for integration_setting_key in ('ENABLE_PLUGINS_URL', 'ENABLE_PLUGINS_INTERFACE'):
    if not InvenTreeSetting.get_setting(integration_setting_key, cache=False):
        InvenTreeSetting.set_setting(integration_setting_key, True, change_user=None)

scan_import_plugin_config, _ = PluginConfig.objects.get_or_create(key=SCAN_IMPORT_PLUGIN_SLUG)
scan_import_plugin_config.activate(True)
print(f'scan-import active={PluginConfig.objects.get(key=SCAN_IMPORT_PLUGIN_SLUG).active}, admin user {admin_username!r} ready')
