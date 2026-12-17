add_subdirectory(kscan)
add_subdirectory_ifdef(CONFIG_TAKO_REGOUT0_3V regout0_3v)
add_subdirectory(bt_status_led)

set(FOUR_COMMON ${CMAKE_CURRENT_SOURCE_DIR}/../../../common)
zephyr_library_named(ec34_mode_manager)
zephyr_library_include_directories(${CMAKE_SOURCE_DIR}/include ${CMAKE_SOURCE_DIR}/module/include/zmk ${FOUR_COMMON})
zephyr_library_sources(${FOUR_COMMON}/modes.c ${FOUR_COMMON}/journal.c)
