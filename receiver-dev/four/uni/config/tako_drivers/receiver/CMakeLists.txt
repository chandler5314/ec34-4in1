set(UNI ${CMAKE_CURRENT_SOURCE_DIR}/../../../../../unifying/deps/unifying/src)
zephyr_library_named(ec34_unifying)
zephyr_library_include_directories(${CMAKE_SOURCE_DIR}/include ${CMAKE_SOURCE_DIR}/module/include/zmk ${UNI})
zephyr_library_compile_definitions(EC34_PORT=1 EC34_DIAGNOSTICS=1)
zephyr_library_sources(
  receiver.c radio.c storage.c
  ${UNI}/aes.c ${UNI}/unifying.c ${UNI}/unifying_state.c
  ${UNI}/unifying_data.c ${UNI}/unifying_error.c ${UNI}/unifying_utils.c
  ${UNI}/unifying_const.c ${UNI}/unifying_buffer.c)
zephyr_ld_options(-Wl,--wrap=zmk_endpoint_send_report)
zephyr_ld_options(-Wl,--wrap=zmk_hid_get_keyboard_report)
zephyr_ld_options(-Wl,--wrap=zmk_hid_get_consumer_report)
zephyr_ld_options(-Wl,--wrap=zmk_hid_keyboard_clear)
zephyr_ld_options(-Wl,--wrap=zmk_hid_consumer_clear)
