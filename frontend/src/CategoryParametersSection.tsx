/**
 * The "Category parameters" block of a receive or part check card: one input per template of the part's category
 * that the supplier did not fill (a select for choices, Yes/No for a checkbox, a value in the template's units, or
 * text), the badge of a kept proposal, the server's refusal of a typed value, the one line about DigiKey's fallback,
 * and the "leave the rest empty" tick; nothing for a category without templates. The wording and the decisions live in
 * categoryParameterForm.ts.
 */
import { Badge, Checkbox, Group, Select, Stack, Text, TextInput } from '@mantine/core';
import React from 'react';

import {
  CHECKBOX_CHOICES,
  type CategoryParameterInputs,
  type CategoryParameterPlan,
  type CategoryParameterRow,
  blankRows,
  digikeyFallbackLine,
  inputKindOf,
  proposalBadgeText,
  rowErrorShown,
  rowsFilledBySupplier,
  rowsHeldBySameQuantity,
  rowsToAsk,
  sameQuantityLine,
  templateIdOf,
  textShown,
  unitsPlaceholderOf,
} from './categoryParameterForm.ts';

export type CategoryParameterActions = {
  typeValue: (parameterTemplateId: number, text: string) => void;
  leaveMissingEmpty: (leave: boolean) => void;
};

function choiceOptions(choices: readonly { value: string; label: string }[], shown: string) {
  const options = choices.map((choice) => ({ value: choice.value, label: choice.label }));
  return shown && !options.some((option) => option.value === shown) ? [{ value: shown, label: shown }, ...options] : options;
}

function CategoryParameterInput({
  row,
  inputs,
  disabled,
  actions,
}: {
  row: CategoryParameterRow;
  inputs: CategoryParameterInputs;
  disabled: boolean;
  actions: CategoryParameterActions;
}) {
  const template = row.template;
  const shown = textShown(row, inputs);
  const error = rowErrorShown(row, inputs);
  const kind = inputKindOf(template);
  const common = {
    'aria-label': template.name,
    size: 'xs' as const,
    w: 240,
    disabled,
    error,
    'data-category-parameter-input': template.name,
    'data-category-parameter-kind': kind,
  };
  if (kind === 'checkbox' || kind === 'choices') {
    const choices = kind === 'checkbox' ? CHECKBOX_CHOICES : template.choices.map((choice) => ({ value: choice, label: choice }));
    return (
      <Select
        {...common}
        placeholder='Pick a value'
        data={choiceOptions(choices, shown)}
        value={shown || null}
        onChange={(value) => actions.typeValue(templateIdOf(row), value ?? '')}
        clearable
        searchable={kind === 'choices'}
      />
    );
  }
  return (
    <TextInput
      {...common}
      placeholder={kind === 'units' ? unitsPlaceholderOf(template.units) : 'value'}
      rightSection={kind === 'units' ? <Text size='xs' c='dimmed'>{template.units}</Text> : undefined}
      rightSectionWidth={kind === 'units' ? 48 : undefined}
      value={shown}
      onChange={(event) => actions.typeValue(templateIdOf(row), event.currentTarget.value)}
      autoComplete='off'
      spellCheck={false}
    />
  );
}

export function CategoryParametersSection({
  plan,
  inputs,
  disabled,
  actions,
  supplierName,
}: {
  plan: CategoryParameterPlan;
  inputs: CategoryParameterInputs;
  disabled: boolean;
  actions: CategoryParameterActions;
  supplierName: string;
}) {
  if (plan.rows.length === 0) return null;
  const asked = rowsToAsk(plan);
  const heldBySameQuantity = rowsHeldBySameQuantity(plan);
  const filledCount = rowsFilledBySupplier(plan).length;
  const blankCount = blankRows(plan, inputs).length;
  const fallbackLine = digikeyFallbackLine(plan);
  return (
    <Stack
      gap={4}
      data-category-parameters={plan.category.category_id}
      data-category-parameters-blank={blankCount}
      data-digikey-fallback-status={plan.digikey_fallback.status}
    >
      <Text size='sm' fw={600}>
        Parameters of {plan.category.pathstring}
      </Text>
      <Text size='xs' c='dimmed' data-category-parameters-summary='true'>
        {filledCount} of {plan.rows.length} filled from {supplierName}
        {asked.length > 0 ? `; ${asked.length} more below` : ''}.
      </Text>
      {asked.map((row) => {
        const badge = proposalBadgeText(row, inputs);
        return (
          <Group
            key={templateIdOf(row)}
            gap='xs'
            wrap='nowrap'
            align='start'
            data-category-parameter={row.template.name}
            data-category-parameter-source={row.source}
          >
            <Text size='sm' w={180} pt={4}>
              {row.template.name}
            </Text>
            <CategoryParameterInput row={row} inputs={inputs} disabled={disabled} actions={actions} />
            {badge && (
              <Badge
                color={row.proposed_source === 'digikey_fallback' ? 'blue' : 'gray'}
                variant='light'
                mt={4}
                data-category-parameter-badge={row.proposed_source ?? ''}
              >
                {badge}
              </Badge>
            )}
          </Group>
        );
      })}
      {heldBySameQuantity.map((row) => (
        <Text
          key={templateIdOf(row)}
          size='xs'
          c='dimmed'
          data-category-parameter={row.template.name}
          data-category-parameter-source={row.source}
          data-same-quantity-as={row.same_quantity_as ?? ''}
        >
          {sameQuantityLine(row)}
        </Text>
      ))}
      {fallbackLine && (
        <Text size='xs' c='dimmed' data-digikey-fallback-line='true'>
          {fallbackLine}
        </Text>
      )}
      {asked.length > 0 && (
        <Checkbox
          size='xs'
          label='Leave the rest empty'
          description={blankCount > 0 ? 'Blank parameters stay empty in InvenTree.' : undefined}
          checked={inputs.leaveMissingEmpty}
          onChange={(event) => actions.leaveMissingEmpty(event.currentTarget.checked)}
          disabled={disabled}
          data-category-parameters-leave-empty='true'
        />
      )}
    </Stack>
  );
}
