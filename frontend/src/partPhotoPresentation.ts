/**
 * The part photo lines of a card. Before Receive: whether the supplier's product photo will become the new part's
 * image (receive_plan.photo_will_be_added), with the photo as a thumbnail. After Receive: what the received details
 * list, in order: the line saying the photo was added (part_photo_attached), then every notice the server sent, which
 * includes why the photo was not added when it was not. Pure, so the wording and order are unit tested.
 */
import type { IdentifyResponse } from './identifyEndpoint.ts';
import type { ReceivePlan, ReceiveResponse } from './receiveEndpoint.ts';

export type PlanPhotoLine = { text: string; thumbnailUrl: string | null };

function supplierNameOf(identify: IdentifyResponse | null | undefined): string {
  return identify?.label?.supplier || 'The supplier';
}

/** Null unless the plan creates a part and the server will add the supplier's photo to it. */
export function planPhotoLine(plan: ReceivePlan, identify: IdentifyResponse): PlanPhotoLine | null {
  if (plan.kind !== 'new_part' || !plan.photo_will_be_added) return null;
  return {
    text: `${supplierNameOf(identify)}'s product photo will be added to the new part as its image.`,
    thumbnailUrl: identify.digikey?.product?.photo_url || null,
  };
}

export type ReceivedDetailLine = { kind: 'part_photo_attached' | 'notice'; text: string };

export function receivedDetailLines(response: ReceiveResponse): ReceivedDetailLine[] {
  const photoLine: ReceivedDetailLine[] = response.part_photo_attached
    ? [{ kind: 'part_photo_attached', text: `${supplierNameOf(response.identify)}'s product photo was added to the part.` }]
    : [];
  const notices: ReceivedDetailLine[] = (response.notices ?? []).map((notice) => ({ kind: 'notice', text: notice }));
  return [...photoLine, ...notices];
}
