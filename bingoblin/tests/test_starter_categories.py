"""Runs only inside InvenTree's test runner: the shipped starter tree file, and the plan and apply endpoints against real
InvenTree rows."""

from django.contrib.auth.models import Group, User
from django.contrib.contenttypes.models import ContentType
from django.urls import reverse

from common.models import ParameterTemplate
from InvenTree.unit_test import InvenTreeTestCase
from InvenTree.validators import validate_physical_units
from part.models import Part, PartCategory, PartCategoryParameterTemplate
from plugin.models import PluginConfig
from stock.models import StockItem
from users.models import RuleSet

from bingoblin.starter_categories.starter_apply import STARTER_APPLIES_METADATA_KEY
from bingoblin.starter_categories.starter_plan import units_agree
from bingoblin.starter_categories.starter_tree import (
    StarterTreeFileError,
    electronics_starter_tree,
    starter_tree_from_json,
)
from bingoblin.tests.test_plugin_integration import PLUGIN_SLUG, BinGoblinPluginTestCase

UNITS_ALLOWED_ON_STARTER_TEMPLATES = {'', 'ohm', 'F', 'H', 'V', 'A', 'W', 'Hz'}
MAXIMUM_QUERIES_PER_CREATED_RECORD = 12
APPLY_ID = '5f1c7e2a-8b3d-4c9e-a1f0-2d4b6c8e0a1b'
ANOTHER_APPLY_ID = '6a2d8f3b-9c4e-4daf-b2a1-3e5c7d9f1b2c'


class StarterTreeFileTest(InvenTreeTestCase):
    """The shipped electronics.json: valid InvenTree units, templates only on leaves, unique names, two levels."""

    def setUp(self):
        super().setUp()
        self.tree = electronics_starter_tree()

    def test_every_template_has_valid_inventree_units_without_prefix_or_none(self):
        for template in self.tree.templates:
            with self.subTest(template=template.name):
                self.assertIn(template.units, UNITS_ALLOWED_ON_STARTER_TEMPLATES)
                if template.units:
                    validate_physical_units(template.units)

    def test_families_are_structural_carry_no_templates_and_leaves_hold_parts(self):
        for family in self.tree.families:
            self.assertTrue(family.category.structural, family.category.path)
            self.assertEqual(family.category.template_names, (), family.category.path)
            self.assertTrue(family.leaves, family.category.path)
            for leaf in family.leaves:
                self.assertFalse(leaf.structural, leaf.path)

    def test_names_are_unique_case_insensitively_and_contain_no_path_separator(self):
        template_names = [each.name.lower() for each in self.tree.templates]
        self.assertEqual(len(template_names), len(set(template_names)))
        family_names = [each.category.name.lower() for each in self.tree.families]
        self.assertEqual(len(family_names), len(set(family_names)))
        for family in self.tree.families:
            leaf_names = [each.name.lower() for each in family.leaves]
            self.assertEqual(len(leaf_names), len(set(leaf_names)), family.category.path)
        for leaf in self.tree.leaves:
            self.assertNotIn('/', leaf.name)

    def test_every_template_is_used_and_fits_inventree_field_lengths(self):
        used = {name.lower() for leaf in self.tree.leaves for name in leaf.template_names}
        self.assertEqual(used, {each.name.lower() for each in self.tree.templates})
        for template in self.tree.templates:
            self.assertLessEqual(len(template.name), 100)
            self.assertLessEqual(len(template.description), 250)
        for leaf in self.tree.leaves:
            self.assertLessEqual(len(leaf.name), 100)
            self.assertLessEqual(len(leaf.description), 250)

    def test_the_tree_is_the_recommended_one(self):
        self.assertEqual(
            [each.category.name for each in self.tree.families],
            [
                'Resistors', 'Capacitors', 'Inductors', 'Timing', 'Protection', 'Diodes', 'Transistors', 'ICs',
                'Connectors', 'Switches', 'Relays', 'Electromechanical', 'Optoelectronics', 'Modules', 'Hardware',
                'Cables', 'PCBs',
            ],
        )
        leaves = self.tree.leaves_by_path()
        self.assertIn('Capacitors/MLCC', leaves)
        self.assertIn('Diodes/Rectifier', leaves)
        self.assertIn('Diodes/Schottky', leaves)
        self.assertEqual(
            leaves['Resistors/SMD'].template_names[:3], ('Resistance', 'Tolerance', 'Power (Watts)')
        )
        self.assertEqual(self.tree.template_named('resistance').units, 'ohm')

    def test_a_file_breaking_the_rules_is_refused(self):
        template = {'name': 'Resistance', 'units': 'ohm', 'description': ''}
        broken_documents = {
            'family with templates': {'name': 'T', 'templates': [template], 'categories': [
                {'path': 'Resistors', 'structural': True, 'templates': ['Resistance']},
            ]},
            'undefined template': {'name': 'T', 'templates': [], 'categories': [
                {'path': 'Resistors'}, {'path': 'Resistors/SMD', 'templates': ['Resistance']},
            ]},
            'leaf before family': {'name': 'T', 'templates': [], 'categories': [{'path': 'Resistors/SMD'}]},
            'three levels': {'name': 'T', 'templates': [], 'categories': [{'path': 'A/B/C'}]},
            'duplicate template': {'name': 'T', 'templates': [template, {**template, 'name': 'RESISTANCE'}]},
            'comma in a choice': {'name': 'T', 'templates': [{**template, 'choices': ['Surface Mount, MLCC']}]},
            'duplicate path': {'name': 'T', 'templates': [], 'categories': [{'path': 'A'}, {'path': 'a'}]},
        }
        for case, document in broken_documents.items():
            with self.subTest(case=case), self.assertRaises(StarterTreeFileError):
                starter_tree_from_json(document)


class UnitsAgreementTest(InvenTreeTestCase):
    def test_units_that_convert_one_to_one_agree_and_others_do_not(self):
        self.assertTrue(units_agree('ohm', 'ohm'))
        self.assertTrue(units_agree(' ohm ', 'ohm'))
        self.assertTrue(units_agree('Ω', 'ohm'))
        self.assertTrue(units_agree('', ''))
        self.assertFalse(units_agree('kohm', 'ohm'))
        self.assertFalse(units_agree('V', 'ohm'))
        self.assertFalse(units_agree('', 'ohm'))
        self.assertFalse(units_agree('ohm', ''))
        self.assertFalse(units_agree('not a unit', 'ohm'))


class StarterCategoriesTestCase(BinGoblinPluginTestCase):
    roles = ['part_category.view', 'part_category.add']

    def setUp(self):
        super().setUp()
        self.tree = electronics_starter_tree()
        self.part_content_type = ContentType.objects.get_for_model(Part)

    def plan(self, expected_code=200, **query):
        return self.get(reverse(f'plugin:{PLUGIN_SLUG}:starter-categories-plan'), query, expected_code=expected_code).data

    def apply(self, selected_leaf_paths=None, expected_code=200, **body):
        body.setdefault('apply_id', None)
        body['selected_leaf_paths'] = (
            [leaf.path for leaf in self.tree.leaves] if selected_leaf_paths is None else selected_leaf_paths
        )
        return self.post(
            reverse(f'plugin:{PLUGIN_SLUG}:starter-categories-apply'),
            body,
            format='json',
            expected_code=expected_code,
            max_query_count=self.apply_query_budget(),
        ).data

    def apply_query_budget(self) -> int:
        """InvenTree spends about 8 queries per created record (savepoint, uniqueness checks, audit log, plugin events)."""
        return 300 + MAXIMUM_QUERIES_PER_CREATED_RECORD * sum(self.tree_totals().values())

    def counts(self) -> dict:
        return {
            'categories': PartCategory.objects.count(),
            'templates': ParameterTemplate.objects.count(),
            'links': PartCategoryParameterTemplate.objects.count(),
        }

    def tree_totals(self, leaves=None) -> dict:
        leaves = self.tree.leaves if leaves is None else leaves
        return {
            'categories': len({leaf.family_name for leaf in leaves}) + len(leaves),
            'templates': len({name.lower() for leaf in leaves for name in leaf.template_names}),
            'links': sum(len(leaf.template_names) for leaf in leaves),
        }

    def leaves_of(self, *family_names):
        return [leaf for leaf in self.tree.leaves if leaf.family_name in family_names]

    def user_with(self, username: str, *, is_staff: bool, part_category_add: bool) -> User:
        user = User.objects.create_user(username=username, password='irrelevant')
        user.is_staff = is_staff
        user.save()
        if part_category_add:
            group = Group.objects.create(name=f'{username} group')
            ruleset = RuleSet.objects.get(group=group, name='part_category')
            ruleset.can_view = True
            ruleset.can_add = True
            ruleset.save()
            user.groups.add(group)
        return user


class StarterCategoriesApplyTest(StarterCategoriesTestCase):
    def test_urls_are_served_under_the_plugin_slug(self):
        self.assertEqual(
            reverse(f'plugin:{PLUGIN_SLUG}:starter-categories-plan'), f'/plugin/{PLUGIN_SLUG}/starter-categories/plan/'
        )
        self.assertEqual(
            reverse(f'plugin:{PLUGIN_SLUG}:starter-categories-apply'), f'/plugin/{PLUGIN_SLUG}/starter-categories/apply/'
        )

    def test_an_empty_database_plans_everything_as_create(self):
        plan = self.plan()
        totals = self.tree_totals()
        self.assertEqual(plan['counts']['categories'], {'create': totals['categories'], 'exists': 0, 'conflict': 0})
        self.assertEqual(plan['counts']['parameter_templates'], {'create': totals['templates'], 'exists': 0, 'conflict': 0})
        self.assertEqual(plan['counts']['category_parameters'], {'create': totals['links'], 'exists': 0, 'conflict': 0})
        self.assertEqual(plan['missing_permissions'], [])
        self.assertTrue(plan['can_apply'])
        self.assertIsNone(plan['parent_category'])
        (resistors,) = [each for each in plan['families'] if each['name'] == 'Resistors']
        self.assertTrue(resistors['structural'])
        (smd,) = [each for each in resistors['leaves'] if each['name'] == 'SMD']
        self.assertEqual(smd['path'], 'Resistors/SMD')
        self.assertEqual(
            smd['templates'][0],
            {'name': 'Resistance', 'units': 'ohm', 'template_status': 'create', 'link_status': 'create', 'conflict_reason': None},
        )
        self.assertEqual(self.counts(), {'categories': 0, 'templates': 0, 'links': 0})

    def test_an_empty_database_gets_the_whole_tree(self):
        answer = self.apply(apply_id=APPLY_ID)
        totals = self.tree_totals()
        self.assertEqual(answer['outcome'], 'applied')
        self.assertFalse(answer['replayed'])
        self.assertEqual(answer['skipped'], [])
        self.assertEqual(self.counts(), totals)
        self.assertEqual(len(answer['created']['categories']), totals['categories'])
        self.assertEqual(len(answer['created']['parameter_templates']), totals['templates'])
        self.assertEqual(len(answer['created']['category_parameters']), totals['links'])
        self.assertEqual(answer['existing'], {'categories': 0, 'parameter_templates': 0, 'category_parameters': 0})
        self.assertIn(f'Created {totals["categories"]} categories', answer['message'])

        capacitors = PartCategory.objects.get(name='Capacitors', parent=None)
        self.assertTrue(capacitors.structural)
        self.assertEqual(capacitors.parameter_templates.count(), 0)
        mlcc = PartCategory.objects.get(name='MLCC', parent=capacitors)
        self.assertFalse(mlcc.structural)
        self.assertEqual(mlcc.pathstring, 'Capacitors/MLCC')
        self.assertEqual(
            [link.template.name for link in mlcc.parameter_templates.order_by('pk')],
            list(self.tree.leaves_by_path()['Capacitors/MLCC'].template_names),
        )
        capacitance = ParameterTemplate.objects.get(name='Capacitance')
        self.assertEqual((capacitance.units, capacitance.model_type, capacitance.enabled), ('F', self.part_content_type, True))
        self.assertEqual(ParameterTemplate.objects.get(name='Shielding').get_choices(), ['Shielded', 'Semi-Shielded', 'Unshielded'])
        self.assertFalse(ParameterTemplate.objects.exclude(model_type=self.part_content_type).exists())

    def test_a_new_part_in_a_leaf_gets_the_leaf_templates_and_none_from_the_family(self):
        self.apply()
        mlcc = PartCategory.objects.get(name='MLCC')
        part = Part.objects.create(name='C 100n 0402', category=mlcc, description='ceramic')
        part.copy_category_parameters(mlcc)
        part_parameters = {parameter.template.name for parameter in part.parameters_list.all()}
        self.assertEqual(part_parameters, set(self.tree.leaves_by_path()['Capacitors/MLCC'].template_names))

    def test_a_rerun_creates_nothing_and_plans_everything_as_existing(self):
        self.apply(apply_id=APPLY_ID)
        before = self.counts()
        answer = self.apply(apply_id=ANOTHER_APPLY_ID)
        self.assertEqual(self.counts(), before)
        self.assertEqual(answer['created'], {'categories': [], 'parameter_templates': [], 'category_parameters': []})
        self.assertEqual(
            answer['existing'],
            {
                'categories': before['categories'],
                'parameter_templates': before['templates'],
                'category_parameters': before['links'],
            },
        )
        self.assertEqual(answer['message'], 'Created 0 categories, 0 parameter templates and 0 category parameters.')
        counts = self.plan()['counts']
        for kind in ('categories', 'parameter_templates', 'category_parameters'):
            self.assertEqual(counts[kind]['create'], 0, kind)
            self.assertEqual(counts[kind]['conflict'], 0, kind)

    def test_a_partly_existing_tree_only_gets_its_gaps_filled_and_nothing_existing_changes(self):
        capacitors = PartCategory.objects.create(name='Capacitors', description='my own', structural=False)
        mlcc = PartCategory.objects.create(name='mlcc', description='my ceramics', parent=capacitors)
        capacitance = ParameterTemplate.objects.create(name='capacitance', units='F', description='my description')
        PartCategoryParameterTemplate.objects.create(category=mlcc, template=capacitance, default_value='100n')
        resistance = ParameterTemplate.objects.create(name='Resistance', units='ohm', model_type=None)

        plan = self.plan()
        (capacitors_plan,) = [each for each in plan['families'] if each['name'] == 'Capacitors']
        self.assertEqual(capacitors_plan['status'], 'exists')
        self.assertEqual(capacitors_plan['category_id'], capacitors.pk)
        self.assertEqual(capacitors_plan['notes'], ['not structural in InvenTree; left as it is'])
        (mlcc_plan,) = [each for each in capacitors_plan['leaves'] if each['name'] == 'MLCC']
        self.assertEqual((mlcc_plan['status'], mlcc_plan['category_id']), ('exists', mlcc.pk))
        statuses = {each['name']: (each['template_status'], each['link_status']) for each in mlcc_plan['templates']}
        self.assertEqual(statuses['Capacitance'], ('exists', 'exists'))
        self.assertEqual(statuses['Tolerance'], ('create', 'create'))

        totals = self.tree_totals()
        answer = self.apply()
        self.assertEqual(answer['skipped'], [])
        self.assertEqual(answer['existing'], {'categories': 2, 'parameter_templates': 2, 'category_parameters': 1})
        self.assertEqual(len(answer['created']['categories']), totals['categories'] - 2)
        self.assertEqual(len(answer['created']['parameter_templates']), totals['templates'] - 2)
        self.assertEqual(len(answer['created']['category_parameters']), totals['links'] - 1)
        self.assertEqual(self.counts(), totals)

        capacitors.refresh_from_db()
        mlcc.refresh_from_db()
        capacitance.refresh_from_db()
        resistance.refresh_from_db()
        self.assertEqual((capacitors.description, capacitors.structural), ('my own', False))
        self.assertEqual((mlcc.name, mlcc.description), ('mlcc', 'my ceramics'))
        self.assertEqual((capacitance.name, capacitance.description), ('capacitance', 'my description'))
        self.assertIsNone(resistance.model_type)
        self.assertEqual(PartCategoryParameterTemplate.objects.get(category=mlcc, template=capacitance).default_value, '100n')
        self.assertEqual(PartCategory.objects.filter(name__iexact='MLCC').count(), 1)

    def test_a_units_conflict_is_reported_skipped_and_left_unchanged(self):
        resistance = ParameterTemplate.objects.create(name='Resistance', units='kohm', description='mine')
        plan = self.plan()
        (template_plan,) = [each for each in plan['templates'] if each['name'] == 'Resistance']
        self.assertEqual(template_plan['status'], 'conflict')
        self.assertEqual(template_plan['existing_units'], 'kohm')
        self.assertEqual(template_plan['conflict_reason'], '"Resistance" exists with units "kohm"; the starter tree wants "ohm"')
        leaves_with_resistance = [leaf for leaf in self.tree.leaves if 'Resistance' in leaf.template_names]
        self.assertEqual(plan['counts']['parameter_templates']['conflict'], 1)
        self.assertEqual(plan['counts']['category_parameters']['conflict'], len(leaves_with_resistance))

        totals = self.tree_totals()
        answer = self.apply()
        skipped_kinds = [(each['kind'], each['name']) for each in answer['skipped']]
        self.assertEqual(skipped_kinds[0], ('parameter_template', 'Resistance'))
        self.assertEqual(
            skipped_kinds[1:], [('category_parameter', f'{leaf.path}: Resistance') for leaf in leaves_with_resistance]
        )
        self.assertTrue(all('kohm' in each['reason'] for each in answer['skipped']))
        self.assertEqual(self.counts()['links'], totals['links'] - len(leaves_with_resistance))
        resistance.refresh_from_db()
        self.assertEqual((resistance.units, resistance.description, resistance.model_type), ('kohm', 'mine', None))
        self.assertFalse(PartCategoryParameterTemplate.objects.filter(template=resistance).exists())

    def test_disabled_checkbox_and_other_model_templates_are_conflicts(self):
        ParameterTemplate.objects.create(name='Tolerance', enabled=False)
        ParameterTemplate.objects.create(name='Composition', checkbox=True)
        ParameterTemplate.objects.create(
            name='Color', model_type=ContentType.objects.get_for_model(StockItem)
        )
        ParameterTemplate.objects.create(name='Package / Case', model_type=self.part_content_type)
        reasons = {each['name']: (each['status'], each['conflict_reason']) for each in self.plan()['templates']}
        self.assertEqual(reasons['Tolerance'], ('conflict', '"Tolerance" exists but is disabled'))
        self.assertEqual(reasons['Composition'], ('conflict', '"Composition" exists as a checkbox'))
        self.assertEqual(reasons['Color'][0], 'conflict')
        self.assertIn('not for parts', reasons['Color'][1])
        self.assertEqual(reasons['Package / Case'], ('exists', None))

    def test_deselected_branches_and_leaves_are_skipped(self):
        selected = self.leaves_of('Resistors') + [self.tree.leaves_by_path()['Capacitors/MLCC']]
        answer = self.apply([leaf.path for leaf in selected])
        self.assertEqual(answer['skipped'], [])
        self.assertEqual(self.counts(), self.tree_totals(selected))
        self.assertEqual(
            sorted(PartCategory.objects.filter(parent=None).values_list('name', flat=True)), ['Capacitors', 'Resistors']
        )
        self.assertEqual(
            list(PartCategory.objects.filter(parent__name='Capacitors').values_list('name', flat=True)), ['MLCC']
        )
        self.assertFalse(ParameterTemplate.objects.filter(name='Inductance').exists())

    def test_nothing_selected_creates_nothing(self):
        answer = self.apply([])
        self.assertEqual(answer['outcome'], 'applied')
        self.assertEqual(self.counts(), {'categories': 0, 'templates': 0, 'links': 0})

    def test_an_unknown_leaf_path_is_refused_and_nothing_is_created(self):
        answer = self.apply(['Resistors/SMD', 'Resistors', 'Nonsense/Leaf'])
        self.assertEqual(answer['outcome'], 'selection_invalid')
        self.assertEqual(answer['unknown_leaf_paths'], ['Nonsense/Leaf', 'Resistors'])
        self.assertEqual(self.counts(), {'categories': 0, 'templates': 0, 'links': 0})

    def test_the_tree_can_go_under_an_existing_parent(self):
        electronics = PartCategory.objects.create(name='Electronics', structural=True)
        PartCategory.objects.create(name='Resistors', description='top-level one, not under Electronics')
        plan = self.plan(parent_category_id=electronics.pk)
        self.assertEqual(plan['parent_category'], {'category_id': electronics.pk, 'pathstring': 'Electronics'})
        self.assertEqual(plan['counts']['categories']['exists'], 0)

        selected = self.leaves_of('Resistors')
        answer = self.apply([leaf.path for leaf in selected], parent_category_id=electronics.pk)
        self.assertEqual(answer['existing']['categories'], 0)
        self.assertEqual(
            sorted(each['pathstring'] for each in answer['created']['categories']),
            sorted(['Electronics/Resistors'] + [f'Electronics/{leaf.path}' for leaf in selected]),
        )
        self.assertEqual(PartCategory.objects.filter(name='Resistors').count(), 2)
        self.assertEqual(self.plan(parent_category_id=electronics.pk)['families'][0]['status'], 'exists')

    def test_a_missing_parent_is_refused(self):
        self.assertIn('error', self.plan(expected_code=400, parent_category_id=9999))
        answer = self.apply(['Resistors/SMD'], parent_category_id=9999)
        self.assertEqual(answer['outcome'], 'parent_category_missing')
        self.assertEqual(self.counts(), {'categories': 0, 'templates': 0, 'links': 0})

    def test_a_malformed_body_is_400(self):
        self.post(
            reverse(f'plugin:{PLUGIN_SLUG}:starter-categories-apply'),
            {'selected_leaf_paths': 'Resistors/SMD'},
            format='json',
            expected_code=400,
        )

    def test_a_category_name_differing_only_in_case_is_reused(self):
        resistors = PartCategory.objects.create(name='resistors', structural=True)
        self.apply([leaf.path for leaf in self.leaves_of('Resistors')])
        self.assertEqual(PartCategory.objects.filter(parent=None).count(), 1)
        self.assertEqual(PartCategory.objects.filter(parent=resistors).count(), len(self.leaves_of('Resistors')))

    def test_an_existing_structural_leaf_is_reused_with_a_note(self):
        diodes = PartCategory.objects.create(name='Diodes', structural=True)
        PartCategory.objects.create(name='Zener', parent=diodes, structural=True)
        (diodes_plan,) = [each for each in self.plan()['families'] if each['name'] == 'Diodes']
        (zener_plan,) = [each for each in diodes_plan['leaves'] if each['name'] == 'Zener']
        self.assertEqual(zener_plan['status'], 'exists')
        self.assertEqual(zener_plan['notes'], ['structural in InvenTree, so parts cannot be filed here; left as it is'])
        self.assertEqual(diodes_plan['notes'], [])


class StarterCategoriesReplayTest(StarterCategoriesTestCase):
    def test_a_retried_apply_id_answers_the_first_result_and_creates_nothing(self):
        first = self.apply(['Resistors/SMD'], apply_id=APPLY_ID)
        before = self.counts()
        retried = self.apply(['Resistors/SMD'], apply_id=APPLY_ID)
        self.assertEqual(self.counts(), before)
        self.assertTrue(retried['replayed'])
        self.assertEqual(len(retried['notices']), 1)
        self.assertEqual(retried['created'], first['created'])
        self.assertEqual(retried['message'], first['message'])
        stored = PluginConfig.objects.get(key=PLUGIN_SLUG).get_metadata(STARTER_APPLIES_METADATA_KEY)
        self.assertEqual(list(stored), [APPLY_ID])
        self.assertNotIn('response', stored[APPLY_ID])

    def test_an_apply_id_of_another_user_is_refused(self):
        self.apply(['Resistors/SMD'], apply_id=APPLY_ID)
        other = self.user_with('other-admin', is_staff=True, part_category_add=True)
        self.client.force_authenticate(user=other)
        answer = self.apply(['Resistors/Arrays'], apply_id=APPLY_ID)
        self.assertEqual(answer['outcome'], 'apply_failed')
        self.assertFalse(PartCategory.objects.filter(name='Arrays').exists())

    def test_only_the_most_recent_applies_are_remembered(self):
        for index in range(7):
            self.apply([], apply_id=f'apply-{index}')
        stored = PluginConfig.objects.get(key=PLUGIN_SLUG).get_metadata(STARTER_APPLIES_METADATA_KEY)
        self.assertEqual(sorted(stored), [f'apply-{index}' for index in range(2, 7)])


class StarterCategoriesPermissionTest(StarterCategoriesTestCase):
    def assert_refused_with(self, user, missing: list[str]):
        self.client.force_authenticate(user=user)
        plan = self.plan()
        self.assertEqual(plan['missing_permissions'], missing)
        self.assertFalse(plan['can_apply'])
        answer = self.apply(['Resistors/SMD'])
        self.assertEqual(answer['outcome'], 'permission_denied')
        self.assertEqual(answer['missing_permissions'], missing)
        self.assertEqual(self.counts(), {'categories': 0, 'templates': 0, 'links': 0})

    def test_a_user_who_is_not_staff_is_refused_even_with_the_role(self):
        self.assert_refused_with(self.user_with('clerk', is_staff=False, part_category_add=True), ['staff'])

    def test_a_staff_user_without_part_category_add_is_refused(self):
        self.assert_refused_with(
            self.user_with('staff-without-role', is_staff=True, part_category_add=False), ['part_category.add']
        )

    def test_a_plain_user_misses_both(self):
        self.assert_refused_with(
            self.user_with('plain', is_staff=False, part_category_add=False), ['staff', 'part_category.add']
        )

    def test_a_superuser_may_apply_without_roles(self):
        superuser = User.objects.create_superuser(username='root', password='irrelevant')
        self.client.force_authenticate(user=superuser)
        self.assertTrue(self.plan()['can_apply'])
        self.assertEqual(self.apply(['Resistors/SMD'])['outcome'], 'applied')
        self.assertTrue(PartCategory.objects.filter(name='SMD').exists())

    def test_staff_with_part_category_add_may_apply(self):
        self.assertEqual(self.apply(['Resistors/SMD'])['outcome'], 'applied')

    def test_an_anonymous_caller_is_refused(self):
        self.client.logout()
        self.client.force_authenticate(user=None)
        self.get(reverse(f'plugin:{PLUGIN_SLUG}:starter-categories-plan'), expected_code=401)
        self.post(
            reverse(f'plugin:{PLUGIN_SLUG}:starter-categories-apply'),
            {'selected_leaf_paths': []},
            format='json',
            expected_code=401,
        )
