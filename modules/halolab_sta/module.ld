/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0 AND MIT
 * Copyright (c) 2026 HaloLab Z30 contributors
 * HaloLab 5 GHz STA high-speed service: position-independent Thumb, entry at 0, no .data/.bss. */
ENTRY(halolab_sta)
SECTIONS
{
  . = 0;
  .text : {
    KEEP(*(.text.entry))
    *(.text .text.*)
    *(.rodata .rodata.*)
    . = ALIGN(4);
  }
  .data : { *(.data .data.*) *(.bss .bss.* COMMON) }
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.attributes) *(.comment) *(.note*) }
}
