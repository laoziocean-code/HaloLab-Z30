# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0 AND MIT
# Copyright (c) 2026 HaloLab Z30 contributors
"""HaloLab 5 GHz STA settings page (PAGE_INDEX = 1010, 4 clean rows)."""

from ...assembly import constant as c, invoke as n
from ..menu.page import ListPage, Row, own_slots
from . import halolab_sta as sta

PAGE_INDEX = 1010
PAGE = ListPage(
    'hlsta',
    PAGE_INDEX,
    'HaloLab 5G STA',
    [
        Row('Switch'),
        Row('Status'),
        Row('Network'),
        Row('Idle timeout'),
        Row('Auto on boot'),
    ],
    slots=own_slots('hlsta'),
    wide=True,
)


def _call(plan, name):
    return n(int(plan.features['halolab_sta']['functions'][name], 16))


def prepare(plan, f, resources, allocation_size):
    info = plan.features['halolab_sta']
    base = int(info['state'], 16)
    sizes = PAGE.reserve(plan, f)
    redraw = f'mov r0,r4;{n(f["render"])}{c("r0", 0x10453AC3)}movs r1,#3;movs r2,#7;{n(0x10453FAC)}'
    return PAGE.prepare(
        plan,
        f,
        resources,
        allocation_size,
        sizes=sizes,
        summary=c('r0', base + sta.OFF_STATUS),
        summary_ascii=True,
        rows={
            0: dict(value=c('r0', base + sta.OFF_SWITCH_TXT), ascii=True, action=_call(plan, 'toggle') + redraw),
            1: dict(value=c('r0', base + sta.OFF_STATUS), ascii=True, action=_call(plan, 'refresh_ui') + redraw),
            2: dict(value=c('r0', base + sta.OFF_NET_TXT), ascii=True, action=_call(plan, 'cycle_net') + redraw),
            3: dict(value=c('r0', base + sta.OFF_IDLE_TXT), ascii=True, action=_call(plan, 'cycle_idle') + redraw),
            4: dict(value=c('r0', base + sta.OFF_AUTOBOOT_TXT), ascii=True, action=_call(plan, 'toggle_autoboot') + redraw),
        },
    )


def finish(plan, f, extension, identifiers):
    plan.features['halolab_sta_control'] = dict(PAGE.finish(plan, f, extension, identifiers), camera_verified=False)
