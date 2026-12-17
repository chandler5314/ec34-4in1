# EC34 nRF52840-only port of Nordic ESB
if(CONFIG_ESB)
  zephyr_include_directories(include)
  zephyr_library_named(ec34__nordic_esb)
  zephyr_library_sources(src/esb.c src/esb_ppi.c)
endif()
