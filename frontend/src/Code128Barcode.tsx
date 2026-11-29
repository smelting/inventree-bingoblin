import React from 'react';

import { code128Bars } from './code128';

const PREFERRED_MODULE_WIDTH_CSS_PIXELS = 3;
const MINIMUM_MODULE_WIDTH_DEVICE_PIXELS = 2;
const BAR_HEIGHT_CSS_PIXELS = 90;

/** A whole number of device pixels per module, so no bar edge is antialiased at any browser zoom or display scale. */
function moduleWidthInCssPixels(): number {
  const devicePixelRatio = window.devicePixelRatio || 1;
  const moduleWidthDevicePixels = Math.max(
    MINIMUM_MODULE_WIDTH_DEVICE_PIXELS,
    Math.round(PREFERRED_MODULE_WIDTH_CSS_PIXELS * devicePixelRatio),
  );
  return moduleWidthDevicePixels / devicePixelRatio;
}

/** Black on white whatever the theme, quiet zones included in the SVG, never scaled to fit its container. */
export function Code128Barcode({ content }: { content: string }) {
  const { bars, totalWidthModules } = code128Bars(content);
  const moduleWidth = moduleWidthInCssPixels();
  return (
    <div style={{ overflowX: 'auto', maxWidth: '100%' }}>
      <svg
        role='img'
        aria-label={`Code 128 barcode ${content}`}
        data-code128-content={content}
        width={totalWidthModules * moduleWidth}
        height={BAR_HEIGHT_CSS_PIXELS}
        viewBox={`0 0 ${totalWidthModules} ${BAR_HEIGHT_CSS_PIXELS}`}
        preserveAspectRatio='none'
        shapeRendering='crispEdges'
        style={{ display: 'block', background: '#ffffff', flexShrink: 0 }}
      >
        <rect x={0} y={0} width={totalWidthModules} height={BAR_HEIGHT_CSS_PIXELS} fill='#ffffff' />
        {bars.map((bar) => (
          <rect key={bar.startModule} x={bar.startModule} y={0} width={bar.widthModules} height={BAR_HEIGHT_CSS_PIXELS} fill='#000000' />
        ))}
      </svg>
    </div>
  );
}
