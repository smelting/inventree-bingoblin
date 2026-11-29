/** Code 128, Code Set B only: printable ASCII 32–126, start B, mod-103 check symbol, stop. Bars as module runs. */

const BAR_AND_SPACE_WIDTHS_BY_SYMBOL_VALUE = [
  '212222', '222122', '222221', '121223', '121322', '131222', '122213', '122312', '132212', '221213',
  '221312', '231212', '112232', '122132', '122231', '113222', '123122', '123221', '223211', '221132',
  '221231', '213212', '223112', '312131', '311222', '321122', '321221', '312212', '322112', '322211',
  '212123', '212321', '232121', '111323', '131123', '131321', '112313', '132113', '132311', '211313',
  '231113', '231311', '112133', '112331', '132131', '113123', '113321', '133121', '313121', '211331',
  '231131', '213113', '213311', '213131', '311123', '311321', '331121', '312113', '312311', '332111',
  '314111', '221411', '431111', '111224', '111422', '121124', '121421', '141122', '141221', '112214',
  '112412', '122114', '122411', '142112', '142211', '241211', '221114', '413111', '241112', '134111',
  '111242', '121142', '121241', '114212', '124112', '124211', '411212', '421112', '421211', '212141',
  '214121', '412121', '111143', '111341', '131141', '114113', '114311', '411113', '411311', '113141',
  '114131', '311141', '411131', '211412', '211214', '211232',
];
const STOP_BAR_AND_SPACE_WIDTHS = '2331112';
const START_CODE_SET_B_SYMBOL_VALUE = 104;
const CHECK_SYMBOL_MODULUS = 103;
const FIRST_CODE_SET_B_CHARACTER_CODE = 32;
const LAST_CODE_SET_B_CHARACTER_CODE = 126;

export const CODE_128_MINIMUM_QUIET_ZONE_MODULES = 10;

export class Code128CodeSetBEncodingError extends Error {}

/** Start B, one value per character, then the mod-103 check value; throws on anything outside ASCII 32–126. */
export function code128CodeSetBSymbolValues(text: string): number[] {
  if (text.length === 0) throw new Code128CodeSetBEncodingError('Code 128 cannot encode an empty text');
  const characterValues = Array.from(text).map((character, position) => {
    const characterCode = character.codePointAt(0)!;
    if (characterCode < FIRST_CODE_SET_B_CHARACTER_CODE || characterCode > LAST_CODE_SET_B_CHARACTER_CODE) {
      throw new Code128CodeSetBEncodingError(
        `Code 128 Code Set B cannot encode U+${characterCode.toString(16).toUpperCase().padStart(4, '0')} ` +
          `at position ${position} of ${JSON.stringify(text)}; only printable ASCII 32–126 is supported`,
      );
    }
    return characterCode - FIRST_CODE_SET_B_CHARACTER_CODE;
  });
  const weightedSum = characterValues.reduce(
    (sum, value, index) => sum + value * (index + 1),
    START_CODE_SET_B_SYMBOL_VALUE,
  );
  return [START_CODE_SET_B_SYMBOL_VALUE, ...characterValues, weightedSum % CHECK_SYMBOL_MODULUS];
}

/** Alternating bar/space widths in modules, starting with a bar, from start symbol through stop; no quiet zones. */
export function code128BarAndSpaceWidths(text: string): number[] {
  const widthDigits =
    code128CodeSetBSymbolValues(text).map((value) => BAR_AND_SPACE_WIDTHS_BY_SYMBOL_VALUE[value]).join('') +
    STOP_BAR_AND_SPACE_WIDTHS;
  return Array.from(widthDigits, Number);
}

/** One '1' (bar) or '0' (space) per module, no quiet zones: the form python-barcode's Code128.build() returns. */
export function code128ModulePattern(text: string): string {
  return code128BarAndSpaceWidths(text)
    .map((width, index) => (index % 2 === 0 ? '1' : '0').repeat(width))
    .join('');
}

export type Code128Bar = { startModule: number; widthModules: number };

/** The dark bars with positions in modules, counted from the outer edge of the left quiet zone. */
export function code128Bars(
  text: string,
  quietZoneModules = CODE_128_MINIMUM_QUIET_ZONE_MODULES,
): { bars: Code128Bar[]; totalWidthModules: number } {
  const bars: Code128Bar[] = [];
  let position = quietZoneModules;
  code128BarAndSpaceWidths(text).forEach((width, index) => {
    if (index % 2 === 0) bars.push({ startModule: position, widthModules: width });
    position += width;
  });
  return { bars, totalWidthModules: position + quietZoneModules };
}
