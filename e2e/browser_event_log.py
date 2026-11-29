"""Records, inside the page, the key and input events Chrome fires, in the Windows recorder page's line format."""

INSTALL_BROWSER_EVENT_LOG_SCRIPT = r"""
() => {
  const visible = (text) => [...(text ?? '')].map((character) =>
    character.charCodeAt(0) < 0x20 ? `<U+${character.charCodeAt(0).toString(16).toUpperCase().padStart(4, '0')}>` : character).join('');
  const modifierNames = (event) => [['ctrl', event.ctrlKey], ['alt', event.altKey], ['shift', event.shiftKey], ['meta', event.metaKey]]
    .filter(([, held]) => held).map(([name]) => name).join('+');
  const lineFor = (event) => {
    if (event.type === 'keydown' || event.type === 'keyup') return `${event.type} key=${visible(event.key)} code=${event.code} mods=${modifierNames(event)}`;
    if (event.type === 'keypress') return `keypress key=${visible(event.key)} charCode=${event.charCode}`;
    if (event.type === 'beforeinput') return `beforeinput type=${event.inputType} data=${visible(event.data)}`;
    return `input data=${visible(event.data)}`;
  };
  window.__scanImportBrowserEventLog = [];
  window.__scanImportUntrustedEventCount = 0;
  for (const eventType of ['keydown', 'keypress', 'beforeinput', 'input', 'keyup']) {
    window.addEventListener(eventType, (event) => {
      if (!event.isTrusted) window.__scanImportUntrustedEventCount += 1;
      window.__scanImportBrowserEventLog.push(lineFor(event));
    }, true);
  }
}
"""


def install_browser_event_log(page) -> None:
    page.evaluate(INSTALL_BROWSER_EVENT_LOG_SCRIPT)


def recorded_browser_event_lines(page) -> list[str]:
    return page.evaluate('window.__scanImportBrowserEventLog')


def untrusted_event_count(page) -> int:
    return page.evaluate('window.__scanImportUntrustedEventCount')
