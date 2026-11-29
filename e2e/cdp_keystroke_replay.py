"""Replays keystroke scripts as trusted key events through the Chrome DevTools Protocol, at scanner speed.

Each CDP command is sent without waiting for the previous one's acknowledgement, so, as with a real scanner,
events pile up in Chrome's input queue whenever the page's main thread is busy (for example re-rendering React).
"""

import asyncio
import time

from keystroke_scripts import WINDOWS_VIRTUAL_KEY_CODE_BY_CODE, Keystroke


def cdp_command_for_keystroke(keystroke: Keystroke) -> tuple[str, dict]:
    """(method, params). A char's virtual key code is its character code, as with WM_CHAR on Windows."""
    if keystroke.type == 'insertText':
        return 'Input.insertText', {'text': keystroke.text}
    if keystroke.type == 'char':
        virtual_key_code = ord(keystroke.text) if len(keystroke.text) == 1 else 0
    else:
        virtual_key_code = WINDOWS_VIRTUAL_KEY_CODE_BY_CODE.get(keystroke.code, 0)
    params = {
        'type': keystroke.type,
        'modifiers': keystroke.cdp_modifier_bits(),
        'key': keystroke.key,
        'code': keystroke.code,
        'windowsVirtualKeyCode': virtual_key_code,
        'nativeVirtualKeyCode': virtual_key_code,
        'location': keystroke.location,
        'isKeypad': keystroke.location == 3,
    }
    if keystroke.type == 'char':
        params['text'] = keystroke.text
        params['unmodifiedText'] = keystroke.text
    return 'Input.dispatchKeyEvent', params


async def wait_until(deadline: float) -> None:
    """Sleeps coarsely, then yields to the event loop until perf_counter reaches deadline: sub-millisecond spacing."""
    while (remaining := deadline - time.perf_counter()) > 0.002:
        await asyncio.sleep(remaining - 0.002)
    while time.perf_counter() < deadline:
        await asyncio.sleep(0)


async def dispatch_keystrokes_pipelined(async_cdp_session, keystrokes: list[Keystroke], delay_scale: float) -> None:
    pending_commands = []
    next_send_time = time.perf_counter()
    for keystroke in keystrokes:
        next_send_time += keystroke.delay_ms * delay_scale / 1000
        await wait_until(next_send_time)
        method, params = cdp_command_for_keystroke(keystroke)
        pending_commands.append(asyncio.ensure_future(async_cdp_session.send(method, params, None)))
        await asyncio.sleep(0)
    await asyncio.gather(*pending_commands)


def replay_keystrokes(page, keystrokes: list[Keystroke], delay_scale: float = 1.0, cdp_session=None) -> None:
    """Types `keystrokes` into whatever has focus on `page`. delay_scale 0 sends everything back to back.

    Uses the async implementation behind Playwright's sync CDPSession (private but stable) so commands can be
    in flight together; Playwright and Chrome keep them in send order.
    """
    cdp_session = cdp_session or page.context.new_cdp_session(page)
    cdp_session._sync(dispatch_keystrokes_pipelined(cdp_session._impl_obj, keystrokes, delay_scale))
