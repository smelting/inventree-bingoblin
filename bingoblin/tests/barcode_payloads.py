"""Barcode payloads for tests.

SITE_* were captured on this site's USB scanner (HID keyboard mode), byte for byte as typed. It sends GS/RS/EOT as
Windows Alt codes, which Chrome on Windows silently drops from an input's value; it sometimes types the header
shifted ('{)>') and occasionally garbles or truncates a long DataMatrix.
SITE_DIGIKEY_RMCF_51R0_WITH_SEPARATORS is a raw evdev capture; its _AS_CHROME_TYPED twin is what reached the input.
SITE_*_BACKTICK_SEPARATORS were typed by a NETUM C750 configured never to press Alt: control characters below 0x20 are
dropped (no RS, no EOT) and every GS is replaced by a backtick.
INVENTREE_* are scans with separators intact, from InvenTree's own supplier barcode tests (order numbers anonymised).
"""

GS = '\x1d'
RS = '\x1e'
EOT = '\x04'

SITE_DIGIKEY_RNCP_75R0 = (
    '[)>06PRNCP0805FTD75R0CT-ND1PRNCP0805FTD75R030PRNCP0805FTD75R0CT-NDK1K1000000110K2000000029D2418'
    '1TE2210102255R111K14LTWQ10011ZPICK12Z100000113Z99999920Z' + '0' * 66
)

SITE_DIGIKEY_RNCP_180R_TRUNCATED_SHIFTED_TAIL = (
    '[)>06PRNCP0805FTD180RCT-ND1PRNCP0805FTD180R30PRNCP0805FTD180RCT-NDK1K1000000110K2000000029D2220'
    '1TE221310165411K14LT' + ')' * 112
)

SITE_DIGIKEY_RMCF_120R_SHIFTED_HEADER_DROPPED_CHARACTERS = (
    '{)>06P738-RMCF0805FT120RCT-ND1PRMCF0805FT120R30P738-RMCF0805FT120RCT-NDK1K1000000110K20000000292228'
    '1T72281B99TP11zK14LTWQ1311ZPICK12Z100000213Z99999920Z' + '0' * 65
)

SITE_DIGIKEY_RMCF_120R = (
    '[)>06P738-RMCF0805FT120RCT-ND1PRMCF0805FT120R30P738-RMCF0805FT120RCT-NDK1K1000000110K2000000029D2228'
    '1TT2281B01TP11K14LTWQ2711ZPICK12Z100000213Z99999920Z' + '0' * 65
)

SITE_DIGIKEY_RMCF_27R0 = (
    '[)>06P738-RMCF0805FT27R0CT-ND1PRMCF0805FT27R030P738-RMCF0805FT27R0CT-NDK1K1000000110K2000000029D2405'
    '1TE2248100727R11K14LTWQ10011ZPICK12Z100000313Z99999920Z' + '0' * 62
)

SITE_DIGIKEY_RMCF_22R0 = (
    '[)>06PRMCF0805FT22R0CT-ND1PRMCF0805FT22R030PRMCF0805FT22R0CT-NDK1K1000000110K2000000029D2411'
    '1TE240710080111K14LTWQ10011ZPICK12Z100000413Z99999920Z' + '0' * 71
)

SITE_DIGIKEY_KEMET_C1206 = (
    '[)>06P399-16441-1-ND1PC1206X224K1RACAUTO30P399-16441-1-NDK1K1000000310K2000000049D2423'
    '1T24230206511K14LMXQ4011ZPICK12Z100000513Z99999920Z' + '0' * 80
)

SITE_DIGIKEY_RMCF_33R0 = (
    '[)>06PRMCF0805FT33R0CT-ND1PRMCF0805FT33R030PRMCF0805FT33R0CT-NDK1K1000000110K2000000029D2250'
    '1TE224310146011K14LTWQ10011ZPICK12Z100000613Z99999920Z' + '0' * 71
)

SITE_DIGIKEY_ROHM_ESR10 = (
    '[)>06P846-ESR10EZPF1R20CT-ND1PESR10EZPF1R2030P846-ESR10EZPF1R20CT-NDK1K1000000510K2000000069D2231'
    '1T12508H11K14LPHQ10011ZPICK12Z1000000713Z99999920Z' + '0' * 70
)

SITE_MOUSER_PART_NUMBER_ONLY = '595-TCAN332DR'

SITE_LCSC = '{pbn:PICK0000000001,on:SO00000000001,pc:C17168,pm:0402WGF0000TCE,qty:10000,mc:,cc:1,pdi:10000001}'

# Real LCSC labels scanned on the bench (Windows Chrome, the usual scanner profile): pc, pm and qty as printed, every
# on, pbn and pdi replaced by a dummy. Bags 2 and 4 share an order and pick batch, as bags 6 and 7 do.
SITE_LCSC_BAGS = (
    '{pbn:PICK0000000011,on:GB0000000011,pc:C25105,pm:0402WGF330JTCE,qty:10000,mc:,cc:1,pdi:100000011,hp:0,wc:ZH}',
    '{pbn:PICK0000000012,on:SO00000000012,pc:C17168,pm:0402WGF0000TCE,qty:10000,mc:,cc:1,pdi:100000012}',
    '{pbn:PICK0000000013,on:SO0000000013,pc:C1592,pm:CL10A105KO8NNNC,qty:1000,mc:,cc:1,pdi:100000013}',
    '{pbn:PICK0000000012,on:SO00000000012,pc:C15195,pm:CL05B103KB5NNNC,qty:2000,mc:,cc:1,pdi:100000014}',
    '{pbn:PICK0000000015,on:SO0000000015,pc:C307331,pm:CL05B104KB54PNC,qty:1500,mc:,cc:1,pdi:100000015}',
    '{pbn:PICK0000000016,on:GB0000000016,pc:C307342,pm:CL05C220JB51PNC,qty:500,mc:,cc:1,pdi:100000016,hp:null,wc:ZH}',
    '{pbn:PICK0000000016,on:GB0000000016,pc:C307339,pm:CL05B473KB5VPNC,qty:1000,mc:,cc:1,pdi:100000017,hp:12,wc:ZH}',
    '{pbn:PICK0000000016,on:GB0000000017,pc:C17819,pm:0805W8F7502T5E,qty:1000,mc:,cc:1,pdi:100000018,hp:11,wc:ZH}',
)

# The two one-dimensional barcodes on an LCSC reel that had no QR code (shapes as seen, values dummies).
LCSC_REEL_X_CODE = 'X10000001'
LCSC_REEL_AL_CODE = 'AL100001'

SITE_ROHM_ESR10_FIELDS = (
    'P846-ESR10EZPF1R20CT-ND',
    '1PESR10EZPF1R20',
    '30P846-ESR10EZPF1R20CT-ND',
    'K',
    '1K10000005',
    '10K200000006',
    '9D2231',
    '1T12508H',
    '11K1',
    '4LPH',
    'Q100',
    '11ZPICK',
    '12Z10000007',
    '13Z999999',
    '20Z' + '0' * 70,
)

SITE_ROHM_ESR10_WITH_SEPARATORS_RESTORED = (
    '[)>' + RS + '06' + GS + GS.join(SITE_ROHM_ESR10_FIELDS) + RS + EOT
)

SITE_DIGIKEY_RMCF_51R0_FIELDS = (
    'P738-RMCF0805FT51R0CT-ND',
    '1PRMCF0805FT51R0',
    '30P738-RMCF0805FT51R0CT-ND',
    'K',
    '1K10000001',
    '10K200000002',
    '9D2222',
    '1TR182005010R',
    '11K1',
    '4LCN',
    'Q100',
    '11ZPICK',
    '12Z1000008',
    '13Z999999',
    '20Z' + '0' * 63,
)

SITE_DIGIKEY_RMCF_51R0_WITH_SEPARATORS = (
    '[)>' + RS + '06' + GS + GS.join(SITE_DIGIKEY_RMCF_51R0_FIELDS) + RS + EOT
)

SITE_DIGIKEY_RMCF_51R0_AS_CHROME_TYPED = (
    '[)>06P738-RMCF0805FT51R0CT-ND1PRMCF0805FT51R030P738-RMCF0805FT51R0CT-NDK1K1000000110K2000000029D2222'
    '1TR182005010R11K14LCNQ10011ZPICK12Z100000813Z99999920Z' + '0' * 63
)

SITE_DIGIKEY_RMCF_33R0_BACKTICK_SEPARATORS = (
    '[)>06`PRMCF0805FT33R0CT-ND`1PRMCF0805FT33R0`30PRMCF0805FT33R0CT-ND`K`1K10000001`10K200000002`9D2250'
    '`1TE2243101460`11K1`4LTW`Q100`11ZPICK`12Z1000006`13Z999999`20Z' + '0' * 71
)

SITE_DIGIKEY_RMCF_51R0_BACKTICK_SEPARATORS = '[)>06`' + '`'.join(SITE_DIGIKEY_RMCF_51R0_FIELDS)

INVENTREE_DIGIKEY_LM358 = (
    '[)>\x1e06\x1dP296-LM358BIDDFRCT-ND\x1d1PLM358BIDDFR\x1dK\x1d1K72991337\x1d'
    '10K85781337\x1d11K1\x1d4LPH\x1dQ10\x1d11ZPICK\x1d12Z15221337\x1d13Z361337'
    '\x1d20Z' + '0' * 175
)

INVENTREE_DIGIKEY_LM358_30P_ONLY = (
    '[)>\x1e06\x1d30P296-LM358BIDDFRCT-ND\x1dK\x1d1K72991337\x1d'
    '10K85781337\x1d11K1\x1d4LPH\x1dQ10\x1d11ZPICK\x1d12Z15221337\x1d13Z361337'
    '\x1d20Z' + '0' * 175
)

INVENTREE_MOUSER_MC34063 = (
    '[)>\x1e06\x1dKP0-1337\x1d14K011\x1d1PMC34063ADR\x1dQ3\x1d11K073121337\x1d4'
    'LMX\x1d1VTI\x1e\x04'
)


def without_separators(payload: str) -> str:
    return payload.replace(GS, '').replace(RS, '').replace(EOT, '')


def as_windows_alt_code_glyphs(payload: str) -> str:
    return payload.replace(GS, '↔').replace(RS, '▲').replace(EOT, '♦')

SITE_DIGIKEY_YAGEO_PREPACK_FIELDS = (
    'J00000000.11111111.22222222.33333333AAAA',
    'PYAG4099CT-ND',
    '1PPU5931FKNPA0U5L',
    '9D2135',
    '14Z210829',
    '1T18K2430282',
    '4LTW',
    '11ZPREPACK',
    '15Z1.0.1',
    '12Z1234567',
    'Q5',
    '13Z0',
    '20Z' + '0' * 113,
)
"""A DigiKey prepack label as the C750 typed it (backtick separators); the J license plate and 12Z are dummies."""
SITE_DIGIKEY_YAGEO_PREPACK_BACKTICK_SEPARATORS = '[)>06`' + '`'.join(SITE_DIGIKEY_YAGEO_PREPACK_FIELDS)


def digikey_picked_label_fields(
    digikey_part_number: str,
    manufacturer_part_number: str,
    date_code: str,
    lot_code: str,
    country_of_origin: str,
    dummy_pick_number: str,
) -> tuple[str, ...]:
    """A picked DigiKey label's fields with the dummy sales order 1K10000001 and invoice 10K200000002."""
    return (
        f'P{digikey_part_number}',
        f'1P{manufacturer_part_number}',
        f'30P{digikey_part_number}',
        'K',
        '1K10000001',
        '10K200000002',
        f'9D{date_code}',
        f'1T{lot_code}',
        '11K1',
        f'4L{country_of_origin}',
        'Q100',
        '11ZPICK',
        f'12Z{dummy_pick_number}',
        '13Z999999',
        '20Z' + '0' * 60,
    )


SITE_DIGIKEY_PANASONIC_ERJ_6DQFR82V_FIELDS = digikey_picked_label_fields(
    'P19306CT-ND', 'ERJ-6DQFR82V', '230928', '5484688639', 'JP', '1000011'
)
SITE_DIGIKEY_SAMSUNG_CL21C101_FIELDS = digikey_picked_label_fields(
    '1276-1261-1-ND', 'CL21C101JCANNNC', '240613', 'BK3ST1X', 'CN', '1000012'
)
SITE_DIGIKEY_SAMSUNG_CL21C102_FIELDS = digikey_picked_label_fields(
    '1276-2981-1-ND', 'CL21C102JCFNNNE', '240419', 'AK3UP4Y', 'PH', '1000013'
)
"""Modelled on three picked labels whose 9D is a six-digit YYMMDD; order, invoice and pick numbers are dummies."""

OBSOLETE_CUT_TAPE_TPS72325DBVT_FIELDS = tuple(
    'Q1' if each == 'Q100' else each
    for each in digikey_picked_label_fields('296-15799-1-ND', 'TPS72325DBVT', '2320', 'LOT0000001', 'MY', '1000014')
)
"""A picked label of one TPS72325DBVT in cut tape (296-15799-1-ND) with no manufacturer, as bought before DigiKey made
it obsolete and kept only the tape-and-reel 296-15799-2-ND; lot, order, invoice and pick numbers are dummies."""

TI_PLUS_SUFFIX_DATE_CODE_TCAN332DR_FIELDS = tuple(
    'Q10' if each == 'Q100' else each
    for each in digikey_picked_label_fields('296-43711-1-ND', 'TCAN332DR', '2325+5', 'LOT0000003', 'MX', '10000009')
)
"""Modelled on a picked TI label whose 9D date code is YYWW followed by +5, once refused as garbled; lot, order,
invoice and pick numbers are dummies."""

PANJIT_UNDERSCORE_SKU_WITHOUT_DATE_AND_LOT_FIELDS = (
    'P3757-P4SMAJ70A_R1_00001CT-ND',
    '1PP4SMAJ70A_R1_00001',
    '30P3757-P4SMAJ70A_R1_00001CT-ND',
    'K',
    '1K10000001',
    '10K200000002',
    '11K1',
    '4LCN',
    'Q5',
    '11ZPICK',
    '12Z10000010',
    '13Z999999',
    '20Z' + '0' * 60,
)
"""Modelled on a picked Panjit label whose DigiKey part number has underscores like its MPN, and which carries no 9D
date code and no 1T lot; once refused as garbled. Order, invoice and pick numbers are dummies."""


def as_backtick_separated(fields: tuple[str, ...]) -> str:
    return '[)>06`' + '`'.join(fields)


def as_group_separated(fields: tuple[str, ...]) -> str:
    return '[)>' + RS + '06' + GS + GS.join(fields) + RS + EOT


OBSOLETE_CUT_TAPE_TPS72325DBVT = as_backtick_separated(OBSOLETE_CUT_TAPE_TPS72325DBVT_FIELDS)


DUMMY_MOUSER_PURCHASE_ORDER = '00000001'
DUMMY_MOUSER_ORDER_LINE = '001'
DUMMY_MOUSER_SALES_ORDER = '000000001'
DUMMY_MOUSER_LOT = '0000000.0'


def mouser_label_fields(
    manufacturer_part_number: str,
    quantity: int,
    manufacturer_name: str,
    country: str,
    date_code: str | None = None,
    lot: str | None = None,
    order_line: str = DUMMY_MOUSER_ORDER_LINE,
    sales_order: str = DUMMY_MOUSER_SALES_ORDER,
) -> tuple[str, ...]:
    """A Mouser bag label's fields in the order Mouser prints them: K, 14K, 1P, Q, 11K, [10D, 1T], 4L, 1V. Order, line,
    sales order and lot are dummies."""
    return (
        f'K{DUMMY_MOUSER_PURCHASE_ORDER}',
        f'14K{order_line}',
        f'1P{manufacturer_part_number}',
        f'Q{quantity}',
        f'11K{sales_order}',
        *((f'10D{date_code}',) if date_code else ()),
        *((f'1T{lot}',) if lot else ()),
        f'4L{country}',
        f'1V{manufacturer_name}',
    )


MOUSER_LABEL_SHAPES = (
    ('GRM32EC72A106KE05L', 10, 'Murata', 'JP', None, None),
    ('TCAN332DR', 2, 'TI', 'MX', None, None),
    ('LTC2865IDE#PBF', 455, 'Analog Devices Inc.', 'MY', '2111', DUMMY_MOUSER_LOT),
    ('TCAN332DR', 5, 'TI', 'MX', None, None),
    ('NTCG103JF103JTDS', 10, 'TDK', 'JP', None, None),
    ('SMD1206B025TF', 10, 'YAGEO', 'CN', None, None),
    ('TLS203B0EJV33XUMA1', 5, 'Infineon', 'MY', None, None),
    ('UCC5304DWVR', 2, 'TI', 'PH', None, None),
)
"""(MPN, quantity, 1V, 4L, 10D, 1T) of eight Mouser bags as this site's NETUM C750 scanned them: real MPNs,
manufacturer names and quantities; every order, line, sales order and lot is a dummy."""

MOUSER_BAGS_BACKTICK_SEPARATED = tuple(as_backtick_separated(mouser_label_fields(*shape)) for shape in MOUSER_LABEL_SHAPES)
MOUSER_TCAN332DR = as_group_separated(mouser_label_fields(*MOUSER_LABEL_SHAPES[1]))
MOUSER_LTC2865 = as_group_separated(mouser_label_fields(*MOUSER_LABEL_SHAPES[2]))
MOUSER_GRM32 = as_group_separated(mouser_label_fields(*MOUSER_LABEL_SHAPES[0]))


DUMMY_TI_SHIP_TRACE_CODE = '0000000AAA'
DUMMY_TI_LOT = '0000000XXX'


def ti_label_fields(
    ti_part_number: str = 'TL082IDR',
    quantity: int = 2500,
    date_code: str = '2401+5',
    assembly_country: str = 'MEX',
    customer_part_number: str = '',
    ship_trace_code: str = DUMMY_TI_SHIP_TRACE_CODE,
    lot: str = DUMMY_TI_LOT,
    finish_state: str = 'TKY',
    revision: str = 'A',
    environmental_category: str = 'EG4',
) -> tuple[str, ...]:
    """A TI 2D standard label's fields in the order real TI-store labels print them: P (empty), 1P, 6P (empty), 2P
    revision, Q, V, 1T, 4W, D (YYWW, mostly with +N), 31T, 20L to 23L, E, 3Z (MSL/peak temperature/floor life;//;
    seal date MMDDYY), L (4 digits), 7K (empty) and N00. Ship trace code, lot, seal date and L code are dummies."""
    return (
        f'P{customer_part_number}',
        f'1P{ti_part_number}',
        '6P',
        f'2P{revision}',
        f'Q{quantity}',
        'V0033317',
        f'1T{ship_trace_code}',
        f'4W{finish_state}',
        f'D{date_code}',
        f'31T{lot}',
        '20LSHE',
        '21LUSA',
        '22LMEX',
        f'23L{assembly_country}',
        f'E{environmental_category}',
        '3Z3/260C/168HR;//;010101',
        'L0000',
        '7K',
        'N00',
    )


TI_TL082IDR = as_group_separated(ti_label_fields())
TI_TL082IDR_BACKTICK_SEPARATED = as_backtick_separated(ti_label_fields())
TI_NO_DIGIKEY_MATCH = as_group_separated(ti_label_fields(ti_part_number='TI0000NOMATCH'))
