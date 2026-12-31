/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0 AND MIT */
/* Copyright (c) 2026 HaloLab Z30 contributors */
SECTIONS
{
    .text 0x0 : {
        *(.text.entry)
        *(.text*)
        *(.rodata*)
    }
    .bss : { *(.bss*) *(COMMON) }
    /DISCARD/ : { *(.comment) *(.ARM.attributes) *(.ARM.exidx*) *(.ARM.extab*) *(.note*) *(.eh_frame*) }
}
