# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0 AND MIT
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
"""Production Quick Share feature (reuses the verified modules/tcp_test Thumb-2 engine).

Unlike the research build (tools/build_tcp_test.py), this production module:
  - uses the prebuilt quickshare_payload.py (no sh / gcc required during card builds);
  - does NOT install ptp_read_name.py when core_api is active (avoids colliding on usb.LOOKUP);
  - exposes a clean 3-row menu + playback i-menu entry via quickshare_ui.py.
"""

import struct

from ...assembly import assemble, constant as c, invoke as n
from ..research import tcp_test as _trial
from . import quickshare_payload

STATE_BYTES = _trial.STATE_BYTES
STATUS_OFFSET = _trial.STATUS_OFFSET
STATUS_BYTES = _trial.STATUS_BYTES
ROW_BYTES = _trial.ROW_BYTES
PHONE_ROWS = _trial.PHONE_ROWS
PHONE_TEXT = _trial.PHONE_TEXT
PHONE_LIST = _trial.PHONE_LIST
COMMANDS = _trial.COMMANDS


def add(plan):
    """Install the Quick Share engine before the menu framework builds its page."""
    if not plan.card:
        raise ValueError('Quick Share requires an SD card build')
    if 'tcp_test' in plan.features:
        raise ValueError('quick-share and tcp_test cannot be combined in one build')
    code = quickshare_payload.CODE
    plan.alloc(bytes(-plan.address % 8))
    payload = plan.alloc(code)
    stubs = {name: plan.alloc(bytes(48)) for name in COMMANDS}
    plan.alloc(bytes(-plan.address % 64))
    head = (
        struct.pack('<4I', stubs['event'] | 1, stubs['entry'] | 1, 0, 0)
        + b'Ready'.ljust(STATUS_BYTES, b'\0')
        + struct.pack('<I', stubs['wifi'] | 1)
    )
    head += b'First saved'.ljust(ROW_BYTES, b'\0')
    if len(head) != PHONE_LIST:
        raise ValueError('Quick Share state and menu texts do not match')
    state = plan.alloc(head + bytes(STATE_BYTES - len(head)))
    for command, name in enumerate(COMMANDS):
        plan.put(
            stubs[name],
            assemble(
                f'push {{r2-r4,lr}};mov r2,r0;mov r3,r1;movs r0,#{command};{c("r1", state)}{n(payload)}pop {{r2-r4,pc}};',
                stubs[name],
                48,
            ),
        )
    plan.features['quick_share'] = dict(
        state=hex(state),
        status=hex(state + STATUS_OFFSET),
        payload=hex(payload),
        payload_bytes=len(code),
        functions={k: hex(v | 1) for k, v in stubs.items()},
        camera_verified=False,
    )
