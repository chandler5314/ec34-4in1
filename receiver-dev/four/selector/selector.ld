ENTRY(selector_reset)
MEMORY {
    APP (rx) : ORIGIN = 0x26000, LENGTH = 0x2000
}
SECTIONS {
    .vectors 0x26000 : { KEEP(*(.vectors)) } > APP
    ASSERT(SIZEOF(.vectors) == 0x100, "Unexpected vector count")
    /* 0x26100 contains two descriptors filled by merge.py.
       Leave the Adafruit single-reset marker at 0x26200 erased. */
    .text 0x26204 : {
        KEEP(*(.text.selector_reset))
        *(.text*) *(.rodata*)
    } > APP
    .ram : { *(.data*) *(.bss*) *(COMMON) } > APP
    ASSERT(SIZEOF(.ram) == 0, "Selector requires RAM initialization")
    /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment*) *(.note*) }
}
