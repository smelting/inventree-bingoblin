"""Runs only inside InvenTree's test runner: every starter alias added in 0.14.0, end to end through /identify/ with the
shipped tree, for an owner who applied the whole tree (every starter template exists).

Each case is a hand-built supplier answer: a recorded product (DigiKey RMCF0805FT33R0, LCSC C17168, Mouser
NTCG103JF103JTDS) with its supplier category and parameters replaced by the ones that supplier gives the part kind, in
that supplier's spelling (LCSC's from its product detail answers, e.g. C13564 for an NTC thermistor). A case says which
template the parameter must fill, or None when it must fill none: a scoped alias outside its supplier categories, such
as LCSC's "Resistance @ 25℃" on a resettable fuse, never fills the thermistor's "Resistance". Nothing reaches a
supplier; the answer caches are dropped between cases, so each case is looked up afresh.
"""

import json
from dataclasses import dataclass

from common.models import ParameterTemplate
from company.models import Company, SupplierPart

from bingoblin.starter_categories.starter_tree import electronics_starter_tree
from bingoblin.tests.digikey_api_test_support import json_response
from bingoblin.tests.lcsc_api_test_support import lcsc_response_with_result_changes
from bingoblin.tests.mouser_api_test_support import mouser_response_with_part_changes
from bingoblin.tests.test_lcsc_integration import LcscTestCase
from bingoblin.tests.test_mouser_integration import MouserTestCase
from bingoblin.tests.test_part_parameters import PartParameterTestCase
from bingoblin.tests.test_receive_integration import CHIP_RESISTOR_DIGIKEY_CATEGORY_ID, product_33r0_with_category_chain

HAND_BUILT_PARAMETER_ID = 990001


@dataclass(frozen=True)
class AliasCase:
    supplier_category: str
    parameter_name: str
    parameter_value: str
    expected_template_name: str | None


DIGIKEY_ALIAS_CASES = (
    AliasCase('NTC Thermistors', 'Resistance in Ohms @ 25°C', '10k', 'Resistance'),
    AliasCase('PTC Thermistors', 'Resistance @ 25°C', '470 Ohms', 'Resistance'),
    AliasCase('NTC Thermistors', 'Resistance Tolerance', '±1%', 'Tolerance'),
    AliasCase('PTC Resettable Fuses', 'Resistance Tolerance', '±20%', None),
    AliasCase('Chip Resistor - Surface Mount', 'Resistance @ 25°C', '33 Ohms', None),
    AliasCase('TVS - Varistors, MOVs', 'Maximum AC Volts', '275V', 'Voltage Rating - AC'),
    AliasCase('TVS - Varistors, MOVs', 'Maximum DC Volts', '350V', 'Voltage Rating - DC'),
    AliasCase('Screws, Bolts', 'Head Style', 'Pan Head', 'Head Type'),
    AliasCase('Screws, Bolts', 'Drive Type', 'Phillips', 'Drive Style'),
    AliasCase('Multiple Conductor Cables', 'Jacket Color', 'Gray', 'Color'),
    AliasCase('Single Zener Diodes', 'Power - Max', '500mW', 'Power (Watts)'),
    AliasCase('Single FETs, MOSFETs', 'Power Dissipation (Max)', '2.5W', 'Power (Watts)'),
    AliasCase('Gates and Inverters', 'Number of Circuits', '4', 'Number of Channels'),
    AliasCase('Fuseholders', 'Number of Circuits', '2', 'Number of Channels'),
    AliasCase('Signal Relays, Up to 2 Amps', 'Contact Rating (Current)', '2A', 'Current Rating (Amps)'),
)

LCSC_ALIAS_CASES = (
    AliasCase('NTC Thermistors', 'Resistance @ 25℃', '10kΩ', 'Resistance'),
    AliasCase('PTC Thermistors', 'Resistance @ 25℃', '10kΩ', 'Resistance'),
    AliasCase('PTC Thermistors', 'Resistance Tolerance', '±50%', 'Tolerance'),
    AliasCase('PTC Resettable Fuses', 'Resistance @ 25℃', '4.7Ω', None),
    AliasCase('PTC Resettable Fuses', 'Resistance Tolerance', '±20%', None),
    AliasCase('NTC Thermistors', 'Power(Watts)', '100mW', 'Power (Watts)'),
    AliasCase('PTC Thermistors', 'Power(Watts)', '250mW', 'Power (Watts)'),
    AliasCase('Single Zener Diodes', 'Pd - Power Dissipation', '500mW', 'Power (Watts)'),
    AliasCase('Power Relays, Over 2 Amps', 'Switching Current(Max)', '10A', 'Current Rating (Amps)'),
    AliasCase('Power Relays, Over 2 Amps', 'Current Rating', '8A', 'Current Rating (Amps)'),
    AliasCase('Chip Resistor - Surface Mount', 'Power(Watts)', '62.5mW', 'Power (Watts)'),
    AliasCase('NTC Thermistors', 'B Constant (25℃/50℃)', '3380K', 'B25/50'),
    AliasCase('NTC Thermistors', 'B Constant (25℃/75℃)', '3410K', 'B25/75'),
    AliasCase('NTC Thermistors', 'B Constant (25℃/85℃)', '3434K', 'B25/85'),
    AliasCase('NTC Thermistors', 'B Constant (25℃/100℃)', '3455K', 'B25/100'),
    AliasCase('NTC Thermistors', 'B Constant Tolerance', '±1%', 'B Value Tolerance'),
    AliasCase('Varistors, MOVs', 'Maximum AC Volts', '300V', 'Voltage Rating - AC'),
    AliasCase('Varistors, MOVs', 'Maximum DC Volts', '385V', 'Voltage Rating - DC'),
    AliasCase('Single IGBTs', 'Collector-Emitter Breakdown Voltage (Vces)', '600V', 'Voltage - Collector Emitter Breakdown (Max)'),
    AliasCase('Single IGBTs', 'Vce Saturation(VCE(sat))', '2.05V@20A,15V', 'Vce(on) (Max) @ Vge, Ic'),
    AliasCase('TRIACs', 'Peak off - state voltage(Vdrm)', '800V', 'Voltage - Off State'),
    AliasCase('TRIACs', 'Current - On State(It(RMS))', '12A', 'Current - On State (It (RMS)) (Max)'),
    AliasCase('TRIACs', 'Current - Gate Trigger(Igt)', '60mA', 'Current - Gate Trigger (Igt) (Max)'),
    AliasCase('Arrays, Edge Type, Mezzanine (Board to Board)', 'System Fit Height', '0.6mm', 'Mated Stacking Heights'),
    AliasCase('Power Connectors', 'Voltage Rating (Max)', '30V', 'Voltage - Rated'),
    AliasCase('Arrays, Edge Type, Mezzanine (Board to Board)', 'Voltage Rating (Max)', '50V', 'Voltage - Rated'),
    AliasCase('Alarms, Buzzers, and Sirens', 'Resonant Frequency', '2.7kHz', 'Frequency'),
    AliasCase('Speakers', 'Resonant Frequency', '650Hz', 'Frequency - Self Resonant'),
    AliasCase('Alarms, Buzzers, and Sirens', 'Current Consumption', '30mA', 'Current - Supply'),
    AliasCase('Speakers', 'Current Consumption', '30mA', None),
    AliasCase('Alarms, Buzzers, and Sirens', 'Sound Pressure Level(SPL)', '85dB', 'Sound Pressure Level (SPL)'),
    AliasCase('Speakers', 'Rated Power', '500mW', 'Power - Rated'),
    AliasCase('Alarms, Buzzers, and Sirens', 'Rated Power', '500mW', None),
)

MOUSER_ALIAS_CASES = (
    AliasCase('Zener Diodes', 'Pd - Power Dissipation', '500 mW', 'Power (Watts)'),
    AliasCase('MOSFET', 'Pd - Power Dissipation', '2.5 W', 'Power (Watts)'),
    AliasCase('NTC Thermistors', 'Pd - Power Dissipation', '100 mW', 'Power (Watts)'),
    AliasCase('NTC Thermistors', 'Case Code - in', '0402', 'Package / Case'),
    AliasCase('Resettable Fuses - PPTC', 'Holding Current', '250 mA', 'Current - Hold (Ih) (Max)'),
    AliasCase('CAN Interface IC', 'Supply Voltage - Max', '3.6 V', 'Voltage - Supply'),
    AliasCase('LDO Voltage Regulators', 'Output Current', '200 mA', 'Current - Output'),
    AliasCase('Multilayer Ceramic Capacitors MLCC - SMD/SMT', 'Dielectric', 'X7S', 'Temperature Coefficient'),
    AliasCase('Film Capacitors', 'Dielectric', 'Polypropylene (PP)', 'Dielectric Material'),
    AliasCase('Aluminum Electrolytic Capacitors - SMD', 'Dielectric', 'Aluminum', None),
)


def create_every_starter_template():
    for template in electronics_starter_tree().templates:
        ParameterTemplate.objects.create(name=template.name, units=template.units, description=template.description)


class StarterAliasCaseAssertions:
    def assert_filled_as_expected(self, planned_parameters: list[dict], case: AliasCase):
        (planned,) = [each for each in planned_parameters if each['digikey_name'] == case.parameter_name]
        if case.expected_template_name is None:
            self.assertNotEqual(planned['resolution'], 'starter_alias', planned)
            self.assertIsNone(planned['template'], planned)
        else:
            self.assertEqual(planned['resolution'], 'starter_alias', planned)
            self.assertEqual(planned['template']['name'], case.expected_template_name)


def digikey_product_with(case: AliasCase):
    body = json.loads(product_33r0_with_category_chain().body.decode('utf-8'))
    product = body['Product']
    product['Category']['ChildCategories'][0]['Name'] = case.supplier_category
    product['Category']['ChildCategories'][0]['CategoryId'] = CHIP_RESISTOR_DIGIKEY_CATEGORY_ID
    product['Parameters'] = [
        {
            'ParameterId': HAND_BUILT_PARAMETER_ID,
            'ParameterText': case.parameter_name,
            'ParameterType': 'String',
            'ValueId': '1',
            'ValueText': case.parameter_value,
        }
    ]
    return json_response(200, body)


class DigiKeyStarterAliasTest(StarterAliasCaseAssertions, PartParameterTestCase):
    def setUp(self):
        super().setUp()
        ParameterTemplate.objects.all().delete()
        create_every_starter_template()

    def test_each_digikey_alias_fills_its_template_only_in_its_supplier_categories(self):
        self.digikey_answers()
        for case in DIGIKEY_ALIAS_CASES:
            with self.subTest(case=case):
                self.transport.remaining_responses.append(digikey_product_with(case))
                self.assert_filled_as_expected(self.identify()['receive_plan']['parameters'], case)


class LcscStarterAliasTest(StarterAliasCaseAssertions, LcscTestCase):
    def setUp(self):
        super().setUp()
        create_every_starter_template()

    def test_each_lcsc_alias_fills_its_template_only_in_its_supplier_categories(self):
        for case in LCSC_ALIAS_CASES:
            with self.subTest(case=case):
                self.lcsc_provider.forget_client()
                self.lcsc_answers(
                    lcsc_response_with_result_changes(
                        'C17168',
                        catalogName=case.supplier_category,
                        paramVOList=[
                            {
                                'paramCode': f'param_{HAND_BUILT_PARAMETER_ID}',
                                'paramNameEn': case.parameter_name,
                                'paramValueEn': case.parameter_value,
                            }
                        ],
                    )
                )
                self.assert_filled_as_expected(self.identify_lcsc()['receive_plan']['parameters'], case)

    def test_a_thermistor_gets_its_resistance_and_a_resettable_fuse_does_not(self):
        thermistor_parameters = [
            {'paramCode': 'param_101', 'paramNameEn': 'Resistance @ 25℃', 'paramValueEn': '10kΩ'},
            {'paramCode': 'param_102', 'paramNameEn': 'Power(Watts)', 'paramValueEn': '100mW'},
        ]
        self.lcsc_answers(
            lcsc_response_with_result_changes('C17168', catalogName='NTC Thermistors', paramVOList=thermistor_parameters)
        )
        planned = {each['digikey_name']: each for each in self.identify_lcsc()['receive_plan']['parameters']}
        self.assertEqual(
            (planned['Resistance @ 25℃']['template']['name'], planned['Resistance @ 25℃']['value']), ('Resistance', '10k')
        )
        self.assertEqual((planned['Power(Watts)']['template']['name'], planned['Power(Watts)']['value']), ('Power (Watts)', '100m'))

        self.lcsc_provider.forget_client()
        self.lcsc_answers(
            lcsc_response_with_result_changes('C17168', catalogName='PTC Resettable Fuses', paramVOList=thermistor_parameters)
        )
        planned = {each['digikey_name']: each for each in self.identify_lcsc()['receive_plan']['parameters']}
        self.assertEqual((planned['Resistance @ 25℃']['resolution'], planned['Resistance @ 25℃']['template']), ('unmatched', None))
        self.assertEqual(planned['Power(Watts)']['template']['name'], 'Power (Watts)')


class MouserStarterAliasTest(StarterAliasCaseAssertions, MouserTestCase):
    def setUp(self):
        super().setUp()
        create_every_starter_template()

    def test_each_mouser_alias_fills_its_template_only_in_its_supplier_categories(self):
        for case in MOUSER_ALIAS_CASES:
            with self.subTest(case=case):
                self.mouser_provider.forget_client()
                self.mouser_answers(
                    mouser_response_with_part_changes(
                        'NTCG103JF103JTDS',
                        Category=case.supplier_category,
                        ProductAttributes=[{'AttributeName': case.parameter_name, 'AttributeValue': case.parameter_value}],
                    )
                )
                self.assert_filled_as_expected(self.identify_mouser()['receive_plan']['parameters'], case)


class MouserPartCheckStarterAliasTest(StarterAliasCaseAssertions, MouserTestCase):
    """A part check plans parameters with the same supplier category as a receive, so scoped aliases count there too."""

    def setUp(self):
        super().setUp()
        create_every_starter_template()
        mouser = Company.objects.create(name='Mouser', is_supplier=True, is_manufacturer=False)
        existing = self.manufacturer_part(self.tdk, 'NTCG103JF103JTDS', 'NTC 10k 0402')
        SupplierPart.objects.create(
            part=existing.part, supplier=mouser, SKU='810-NTCG103JF103JTDS', manufacturer_part=existing
        )

    def test_a_part_check_fills_a_scoped_alias_only_in_its_supplier_categories(self):
        for case in MOUSER_ALIAS_CASES[-3:]:
            with self.subTest(case=case):
                self.mouser_provider.forget_client()
                self.mouser_answers(
                    mouser_response_with_part_changes(
                        'NTCG103JF103JTDS',
                        Category=case.supplier_category,
                        ProductAttributes=[{'AttributeName': case.parameter_name, 'AttributeValue': case.parameter_value}],
                    )
                )
                check_plan = self.identify_mouser(check_mode='part_check')['check_plan']
                self.assert_filled_as_expected(check_plan['part_check']['parameters'], case)
