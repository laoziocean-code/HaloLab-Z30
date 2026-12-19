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
