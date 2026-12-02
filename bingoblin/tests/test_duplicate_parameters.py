"""Runs only inside InvenTree's test runner: one template per quantity. The matcher's order (parameter_template_matching.py)
and Settings › Duplicate parameters (duplicate_parameter_views.py): list, preview, merge and delete against real
InvenTree rows, with every permission checked on the server. No supplier is asked anything.
"""

from django.contrib.auth.models import Group, User
from django.contrib.contenttypes.models import ContentType
from django.urls import reverse

from common.models import Parameter, ParameterTemplate
from part.models import Part, PartCategory, PartCategoryParameterTemplate
from plugin.models import PluginConfig
from users.models import RuleSet

from bingoblin.receiving.merged_parameter_templates import (
    MERGED_PARAMETER_TEMPLATES_METADATA_KEY,
    MergedParameterTemplates,
)
from bingoblin.receiving.parameter_template_matching import (
    ParameterQuantities,
    ParameterResolution,
    ParameterTemplateMatcher,
)
from bingoblin.receiving.remembered_parameter_mappings import part_parameter_templates
from bingoblin.tests.test_plugin_integration import PLUGIN_SLUG, BinGoblinPluginTestCase


class OneQuantityTestCase(BinGoblinPluginTestCase):
    roles = ['part.view', 'part.change', 'part_category.view', 'part_category.change']

    def setUp(self):
        super().setUp()
        self.part_content_type = ContentType.objects.get_for_model(Part)
        self.package_case = ParameterTemplate.objects.create(name='Package / Case')
        self.package = ParameterTemplate.objects.create(name='Package')
        self.voltage_rated = ParameterTemplate.objects.create(name='Voltage - Rated', units='V')
        self.voltage_rating = ParameterTemplate.objects.create(name='Voltage Rating', units='V')
        self.capacitors = PartCategory.objects.create(name='Capacitors')

    def matched(self, supplier_key: str, parameter_name: str, category_templates=None, merged=None):
        quantities = ParameterQuantities(part_parameter_templates().in_bulk(), merged or {})
        category_template_ids = (
            frozenset(each.pk for each in category_templates) if category_templates is not None else None
        )
        match = ParameterTemplateMatcher(quantities, supplier_key, None, category_template_ids).automatic_match(
            parameter_name, None
        )
        return match.resolution, match.template.name if match.template is not None else None


class MatcherOrderTest(OneQuantityTestCase):
    def test_before_a_category_the_alias_target_beats_a_template_named_like_the_alias(self):
        self.assertEqual(self.matched('lcsc', 'Package'), (ParameterResolution.STARTER_ALIAS, 'Package / Case'))
        self.assertEqual(self.matched('lcsc', 'Voltage Rating'), (ParameterResolution.STARTER_ALIAS, 'Voltage - Rated'))

    def test_the_category_template_comes_first(self):
        self.assertEqual(
            self.matched('lcsc', 'Package', [self.package_case, self.voltage_rated]),
            (ParameterResolution.STARTER_ALIAS, 'Package / Case'),
        )
        self.assertEqual(
            self.matched('lcsc', 'Voltage Rating', [self.voltage_rating]),
            (ParameterResolution.NAME_MATCH, 'Voltage Rating'),
        )
        self.assertEqual(
            self.matched('digikey', 'Voltage - Rated', [self.voltage_rating]),
            (ParameterResolution.SAME_QUANTITY, 'Voltage Rating'),
        )

    def test_outside_the_category_only_when_nothing_in_it_matches(self):
        self.assertEqual(
            self.matched('digikey', 'Voltage - Rated', [self.package_case]),
            (ParameterResolution.NAME_MATCH, 'Voltage - Rated'),
        )

    def test_with_two_category_templates_of_one_quantity_the_alias_decides(self):
        self.assertEqual(
            self.matched('digikey', 'Voltage', [self.voltage_rated, self.voltage_rating]),
            (ParameterResolution.STARTER_ALIAS, 'Voltage - Rated'),
        )

    def test_a_merged_name_fills_its_canonical_template_and_never_itself(self):
        merged = {'package': self.package_case.pk}
        self.assertEqual(
            self.matched('mouser', 'Package', merged=merged), (ParameterResolution.MERGED_NAME, 'Package / Case')
        )
        self.assertEqual(
            self.matched('mouser', 'Package', [self.package], merged=merged),
            (ParameterResolution.MERGED_NAME, 'Package / Case'),
        )


class DuplicateParametersTestCase(OneQuantityTestCase):
    def setUp(self):
        super().setUp()
        self.parts = {
            name: Part.objects.create(name=name, description='dummy', category=self.capacitors, component=True)
            for name in ('Cap A', 'Cap B', 'Cap C', 'Cap D')
        }

    def set_parameter(self, part_name: str, template: ParameterTemplate, value: str) -> None:
        Parameter.objects.create(
            model_type=self.part_content_type, model_id=self.parts[part_name].pk, template=template, data=value
        )

    def values_of(self, part_name: str) -> dict:
        return {
            each.template.name: each.data
            for each in Parameter.objects.filter(model_type=self.part_content_type, model_id=self.parts[part_name].pk)
        }

    def listing(self) -> dict:
        return self.get(reverse(f'plugin:{PLUGIN_SLUG}:parameter-duplicates'), expected_code=200).data

    def preview(self, template: ParameterTemplate) -> dict:
        return self.post(
            reverse(f'plugin:{PLUGIN_SLUG}:parameter-duplicates-preview'),
            {'duplicate_template_id': template.pk},
            format='json',
            expected_code=200,
        ).data

    def merge(self, duplicate: ParameterTemplate, canonical: ParameterTemplate, rows: list[dict]) -> dict:
        return self.post(
            reverse(f'plugin:{PLUGIN_SLUG}:parameter-duplicates-merge'),
            {
                'duplicate_template_id': duplicate.pk,
                'canonical_template_id': canonical.pk,
                'parts': [{'part_id': each['part_id'], 'action': each['action']} for each in rows],
            },
            format='json',
            expected_code=200,
        ).data

    def delete_template(self, template: ParameterTemplate, confirm_name: str) -> dict:
        return self.post(
            reverse(f'plugin:{PLUGIN_SLUG}:parameter-duplicates-delete'),
            {'duplicate_template_id': template.pk, 'confirm_name': confirm_name},
            format='json',
            expected_code=200,
        ).data

    def forget(self, duplicate_name: str) -> dict:
        return self.post(
            reverse(f'plugin:{PLUGIN_SLUG}:parameter-duplicates-forget'),
            {'duplicate_name': duplicate_name},
            format='json',
            expected_code=200,
        ).data

    def user_with(self, username: str, *, is_staff: bool, rulesets: dict[str, tuple[str, ...]]) -> User:
        user = User.objects.create_user(username=username, password='irrelevant')
        user.is_staff = is_staff
        user.save()
        group = Group.objects.create(name=f'{username} group')
        for ruleset_name, permissions in rulesets.items():
            ruleset = RuleSet.objects.get(group=group, name=ruleset_name)
            for permission in permissions:
                setattr(ruleset, f'can_{permission}', True)
            ruleset.save()
        user.groups.add(group)
        return user

    def with_every_kind_of_package_row(self) -> None:
        self.set_parameter('Cap A', self.package, '0402')
        self.set_parameter('Cap B', self.package, '0603')
        self.set_parameter('Cap B', self.package_case, '0805 (2012 Metric)')
        self.set_parameter('Cap C', self.package, '0402')
        self.set_parameter('Cap C', self.package_case, '0402')
        self.set_parameter('Cap D', self.package, '')


class DuplicateListTest(DuplicateParametersTestCase):
    def test_duplicates_are_listed_with_their_canonical_template_and_use(self):
        self.with_every_kind_of_package_row()
        PartCategoryParameterTemplate.objects.create(category=self.capacitors, template=self.package)
        ParameterTemplate.objects.create(name='Type')
        listing = self.listing()
        by_name = {each['duplicate']['name']: each for each in listing['duplicates']}
        self.assertEqual(set(by_name), {'Package', 'Voltage Rating'})
        self.assertEqual(by_name['Package']['canonical']['name'], 'Package / Case')
        self.assertEqual(
            (by_name['Package']['part_count'], by_name['Package']['category_link_count'], by_name['Package']['deletable']),
            (4, 1, False),
        )
        self.assertEqual((by_name['Voltage Rating']['part_count'], by_name['Voltage Rating']['deletable']), (0, True))
        self.assertEqual(
            (listing['may_merge'], listing['may_relink_categories'], listing['may_delete_templates']), (True, True, True)
        )
        self.assertEqual(listing['merged'], [])

    def test_a_name_without_its_canonical_template_is_no_duplicate(self):
        self.voltage_rated.delete()
        self.assertEqual([each['duplicate']['name'] for each in self.listing()['duplicates']], ['Package'])


class MergedStarterPairsListTest(DuplicateParametersTestCase):
    def test_the_three_merged_pairs_are_listed_so_an_existing_database_can_merge_them(self):
        canonical_by_duplicate = {
            'Power - Max': 'Power (Watts)',
            'Power Dissipation (Max)': 'Power (Watts)',
            'Number of Circuits': 'Number of Channels',
            'Contact Rating (Current)': 'Current Rating (Amps)',
        }
        for name, units in (('Power (Watts)', 'W'), ('Number of Channels', ''), ('Current Rating (Amps)', 'A')):
            ParameterTemplate.objects.create(name=name, units=units)
        for name, units in (
            ('Power - Max', 'W'),
            ('Power Dissipation (Max)', 'W'),
            ('Number of Circuits', ''),
            ('Contact Rating (Current)', 'A'),
        ):
            ParameterTemplate.objects.create(name=name, units=units)
        listed = {each['duplicate']['name']: each['canonical']['name'] for each in self.listing()['duplicates']}
        for duplicate_name, canonical_name in canonical_by_duplicate.items():
            self.assertEqual(listed.get(duplicate_name), canonical_name)

    def test_a_power_max_value_moves_into_power_watts(self):
        power_watts = ParameterTemplate.objects.create(name='Power (Watts)', units='W')
        power_max = ParameterTemplate.objects.create(name='Power - Max', units='W')
        self.set_parameter('Cap A', power_max, '500mW')
        (row,) = self.preview(power_max)['rows']
        self.assertEqual(row['action'], 'move')
        self.merge(power_max, power_watts, [row])
        self.assertEqual(set(self.values_of('Cap A')), {'Power (Watts)'})


class DuplicatePreviewTest(DuplicateParametersTestCase):
    def test_each_part_gets_one_action_and_nothing_is_written(self):
        self.with_every_kind_of_package_row()
        before = Parameter.objects.count()
        preview = self.preview(self.package)
        self.assertEqual(preview['outcome'], 'preview')
        self.assertEqual(
            [(each['part_name'], each['action'], each['value']) for each in preview['rows']],
            [
                ('Cap A', 'move', '0402'),
                ('Cap B', 'conflict', None),
                ('Cap C', 'remove_same', None),
                ('Cap D', 'remove_empty', None),
            ],
        )
        self.assertIn('"0805 (2012 Metric)" in Package / Case', preview['rows'][1]['reason'])
        self.assertEqual(preview['counts'], {'move': 1, 'remove_same': 1, 'remove_empty': 1, 'conflict': 1, 'unreadable': 0})
        self.assertEqual(Parameter.objects.count(), before)

    def test_values_with_units_compare_as_numbers(self):
        self.set_parameter('Cap A', self.voltage_rating, '50')
        self.set_parameter('Cap A', self.voltage_rated, '50 V')
        self.set_parameter('Cap B', self.voltage_rating, '25')
        rows = {each['part_name']: each for each in self.preview(self.voltage_rating)['rows']}
        self.assertEqual(rows['Cap A']['action'], 'remove_same')
        self.assertEqual((rows['Cap B']['action'], rows['Cap B']['value']), ('move', '25'))

    def test_a_template_that_is_no_duplicate_is_refused(self):
        self.assertEqual(self.preview(self.package_case)['outcome'], 'not_a_duplicate')


class DuplicateMergeTest(DuplicateParametersTestCase):
    def test_the_merge_moves_removes_skips_conflicts_and_keeps_the_template(self):
        self.with_every_kind_of_package_row()
        PartCategoryParameterTemplate.objects.create(category=self.capacitors, template=self.package, default_value='')
        preview = self.preview(self.package)
        merged = self.merge(self.package, self.package_case, preview['rows'])
        self.assertEqual(merged['outcome'], 'merged')
        self.assertEqual([each['part_name'] for each in merged['moved']], ['Cap A'])
        self.assertEqual([each['part_name'] for each in merged['removed']], ['Cap C', 'Cap D'])
        self.assertEqual([each['part_id'] for each in merged['skipped']], [self.parts['Cap B'].pk])
        self.assertEqual(self.values_of('Cap A'), {'Package / Case': '0402'})
        self.assertEqual(self.values_of('Cap B'), {'Package': '0603', 'Package / Case': '0805 (2012 Metric)'})
        self.assertEqual(self.values_of('Cap C'), {'Package / Case': '0402'})
        self.assertEqual(self.values_of('Cap D'), {})
        self.assertTrue(ParameterTemplate.objects.filter(pk=self.package.pk).exists())
        self.assertEqual(merged['category_links_moved'], 1)
        self.assertTrue(
            PartCategoryParameterTemplate.objects.filter(category=self.capacitors, template=self.package_case).exists()
        )
        self.assertEqual(merged['duplicate']['part_count'], 1)
        self.assertTrue(merged['duplicate']['merged_before'])

        record = PluginConfig.objects.get(key=PLUGIN_SLUG).metadata[MERGED_PARAMETER_TEMPLATES_METADATA_KEY]['package']
        self.assertEqual(
            (record['canonical_template_id'], record['moved_count'], record['removed_count'], record['conflict_count']),
            (self.package_case.pk, 1, 2, 1),
        )
        self.assertEqual(record['merged_by_username'], self.user.username)
        self.assertEqual(len(record['history']), 1)
        self.assertEqual(
            MergedParameterTemplates(PLUGIN_SLUG).canonical_template_ids_by_merged_name(), {'package': self.package_case.pk}
        )
        self.assertEqual([each['duplicate_name'] for each in self.listing()['merged']], ['Package'])

    def test_only_the_parts_shown_with_the_action_shown_are_merged(self):
        self.with_every_kind_of_package_row()
        rows = self.preview(self.package)['rows']
        self.set_parameter('Cap A', self.package_case, '0603')
        merged = self.merge(self.package, self.package_case, [each for each in rows if each['part_name'] == 'Cap A'])
        self.assertEqual(merged['moved'], [])
        self.assertIn('Changed since the preview', merged['skipped'][0]['reason'])
        self.assertEqual(self.values_of('Cap A'), {'Package': '0402', 'Package / Case': '0603'})
        self.assertEqual(self.values_of('Cap C'), {'Package': '0402', 'Package / Case': '0402'})

    def test_a_conflict_sent_as_a_move_is_not_written(self):
        self.with_every_kind_of_package_row()
        merged = self.merge(self.package, self.package_case, [{'part_id': self.parts['Cap B'].pk, 'action': 'move'}])
        self.assertEqual(merged['moved'], [])
        self.assertEqual(self.values_of('Cap B'), {'Package': '0603', 'Package / Case': '0805 (2012 Metric)'})

    def test_merging_needs_part_change(self):
        self.with_every_kind_of_package_row()
        rows = self.preview(self.package)['rows']
        self.client.force_authenticate(self.user_with('viewer', is_staff=True, rulesets={'part': ('view',)}))
        self.assertFalse(self.listing()['may_merge'])
        self.assertEqual(self.merge(self.package, self.package_case, rows)['outcome'], 'permission_denied')
        self.assertEqual(self.values_of('Cap A'), {'Package': '0402'})
        self.assertNotIn(MERGED_PARAMETER_TEMPLATES_METADATA_KEY, PluginConfig.objects.get(key=PLUGIN_SLUG).metadata or {})

    def test_category_links_stay_without_part_category_change(self):
        self.set_parameter('Cap A', self.package, '0402')
        PartCategoryParameterTemplate.objects.create(category=self.capacitors, template=self.package)
        rows = self.preview(self.package)['rows']
        self.client.force_authenticate(
            self.user_with('clerk', is_staff=False, rulesets={'part': ('view', 'change')})
        )
        merged = self.merge(self.package, self.package_case, rows)
        self.assertEqual((merged['category_links_moved'], merged['category_links_left']), (0, 1))
        self.assertEqual(self.values_of('Cap A'), {'Package / Case': '0402'})

    def test_a_canonical_template_that_changed_since_the_preview_is_refused(self):
        self.set_parameter('Cap A', self.package, '0402')
        rows = self.preview(self.package)['rows']
        self.assertEqual(self.merge(self.package, self.voltage_rated, rows)['outcome'], 'canonical_changed')
        self.assertEqual(self.values_of('Cap A'), {'Package': '0402'})


class DuplicateDeleteTest(DuplicateParametersTestCase):
    def test_delete_needs_staff_the_exact_name_and_no_use(self):
        self.set_parameter('Cap A', self.package, '0402')
        self.client.force_authenticate(
            self.user_with('clerk', is_staff=False, rulesets={'part': ('view', 'change', 'delete')})
        )
        self.assertEqual(self.delete_template(self.package, 'Package')['outcome'], 'permission_denied')
        self.client.force_authenticate(self.user)
        self.assertEqual(self.delete_template(self.package, 'package ')['outcome'], 'not_confirmed')
        self.assertEqual(self.delete_template(self.package, 'Package')['outcome'], 'still_used')
        self.assertTrue(ParameterTemplate.objects.filter(pk=self.package.pk).exists())

        self.merge(self.package, self.package_case, self.preview(self.package)['rows'])
        self.assertEqual(self.delete_template(self.package, 'Package')['outcome'], 'deleted')
        self.assertFalse(ParameterTemplate.objects.filter(pk=self.package.pk).exists())
        self.assertEqual(self.values_of('Cap A'), {'Package / Case': '0402'})

    def test_a_template_that_is_no_duplicate_is_never_deleted(self):
        self.assertEqual(self.delete_template(self.package_case, 'Package / Case')['outcome'], 'not_a_duplicate')
        self.assertTrue(ParameterTemplate.objects.filter(pk=self.package_case.pk).exists())


class ForgetMergeTest(DuplicateParametersTestCase):
    def test_forgetting_a_merge_drops_its_record_and_needs_part_change(self):
        self.set_parameter('Cap A', self.package, '0402')
        self.merge(self.package, self.package_case, self.preview(self.package)['rows'])
        self.client.force_authenticate(self.user_with('viewer', is_staff=True, rulesets={'part': ('view',)}))
        self.assertEqual(self.forget('Package')['outcome'], 'permission_denied')
        self.assertEqual(MergedParameterTemplates(PLUGIN_SLUG).canonical_template_ids_by_merged_name(), {'package': self.package_case.pk})

        self.client.force_authenticate(self.user)
        self.assertEqual(self.forget(' package ')['outcome'], 'forgotten')
        self.assertEqual(MergedParameterTemplates(PLUGIN_SLUG).canonical_template_ids_by_merged_name(), {})
        self.assertEqual(self.listing()['merged'], [])
        self.assertEqual(self.forget('Package')['outcome'], 'not_found')
        self.assertEqual(self.values_of('Cap A'), {'Package / Case': '0402'})
