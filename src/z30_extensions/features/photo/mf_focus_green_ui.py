# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0 AND MIT
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
"""MF07 non-CPU lens focus-green feedback toggle page (default OFF).

Saved in Z30/WL.CFG (tag WLM1) and legacy WL-MFG.CFG. Exports plan.mfgreen_get
so the 0x1039CB18 hook stays completely inert when OFF.
"""

from ..menu.page import ListPage, Pick, Save, own_slots

PAGE_INDEX = 1009
LABELS = ('OFF', 'ON')
MAGIC = 0x314D4C57  # WLM1
STATE_BYTES = 16
PAGE = ListPage(
    'mfgreen',
    PAGE_INDEX,
    'MF focus green',
    [Pick('MF focus green', LABELS)],
    direct=True,
    slots=own_slots('mf_green'),
    save=Save(MAGIC, 'WL-MFG.CFG'),
    state_bytes=STATE_BYTES,
)


def prepare(plan, f, resources, allocation_size):
    page = PAGE.prepare(plan, f, resources, allocation_size)
    plan.mfgreen_get = f['mfgreen_get']
    return page


def finish(plan, f, extension, identifiers):
    plan.features['mf_focus_green_control'] = dict(
        PAGE.finish(plan, f, extension, identifiers),
        default=LABELS[0],
        labels=list(LABELS),
        camera_verified=False,
    )
