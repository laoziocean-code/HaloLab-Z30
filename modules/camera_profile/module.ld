/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0 */
/* Copyright (c) 2026 HaloLab Z30 contributors */
/* Camera Profile Manager payload: one flat position-independent blob, entry at offset 0. */
ENTRY(camera_profile_entry)
SECTIONS
{
  . = 0;
  .text : {
    KEEP(*(.text.entry))
    *(.text .text.*)
    *(.rodata .rodata.*)
    *(.data .data.*)
    . = ALIGN(8);
    *(.bss .bss.* COMMON)
    . = ALIGN(4);
  }
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.attributes) *(.comment) *(.note*) }
}
