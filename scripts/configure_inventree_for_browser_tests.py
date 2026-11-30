"""Run inside `manage.py shell` (a read-only command, so InvenTree skips its user-profile signal): idempotently creates the admin login, enables URL and UI plugin integration, and activates bingoblin.

It also creates the receiving clerk without part.add (BROWSER_TEST_USER_WITHOUT_PART_ADD_USERNAME), a non-staff user
whose only group may view every role and add stock and purchase-order records (companies) but not parts, so a browser
test can prove a receive that would create a part is refused and writes nothing."""

import os

from common.models import InvenTreeSetting
from django.contrib.auth import get_user_model
from plugin.models import PluginConfig
from django.contrib.auth.models import Group
from users.models import RuleSet, UserProfile
from users.ruleset import RULESET_NAMES
from users.tasks import update_group_roles

BINGOBLIN_PLUGIN_SLUG = 'bingoblin'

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

bingoblin_plugin_config, _ = PluginConfig.objects.get_or_create(key=BINGOBLIN_PLUGIN_SLUG)
bingoblin_plugin_config.activate(True)
ROLES_THE_USER_WITHOUT_PART_ADD_MAY_ADD_TO = ('stock', 'purchase_order')
group_without_part_add, _ = Group.objects.get_or_create(name='bingoblin-e2e-receiving-without-part-add')
for role_name in RULESET_NAMES:
    rule_set, _ = RuleSet.objects.get_or_create(group=group_without_part_add, name=role_name)
    rule_set.can_view = True
    rule_set.can_add = role_name in ROLES_THE_USER_WITHOUT_PART_ADD_MAY_ADD_TO
    rule_set.can_change = role_name in ROLES_THE_USER_WITHOUT_PART_ADD_MAY_ADD_TO
    rule_set.can_delete = False
    rule_set.save()
update_group_roles(group_without_part_add)
user_without_part_add_username = os.environ['BROWSER_TEST_USER_WITHOUT_PART_ADD_USERNAME']
user_without_part_add, _ = get_user_model().objects.get_or_create(
    username=user_without_part_add_username, defaults={'email': f'{user_without_part_add_username}@example.invalid'}
)
user_without_part_add.is_staff = False
user_without_part_add.is_superuser = False
user_without_part_add.is_active = True
user_without_part_add.set_password(os.environ['BROWSER_TEST_USER_WITHOUT_PART_ADD_PASSWORD'])
user_without_part_add.save()
UserProfile.objects.get_or_create(user=user_without_part_add)
user_without_part_add.groups.set([group_without_part_add])

print(f'bingoblin active={PluginConfig.objects.get(key=BINGOBLIN_PLUGIN_SLUG).active}, admin user {admin_username!r} and user {user_without_part_add_username!r} without part.add ready')
