#pragma once
#include <stddef.h>
#include <sys/types.h>
typedef ssize_t (*settings_read_cb)(void *, void *, size_t);
typedef int (*settings_load_direct_cb)(const char *, size_t, settings_read_cb, void *, void *);
int settings_load_subtree_direct(const char *, settings_load_direct_cb, void *);
int settings_save_one(const char *, const void *, size_t);

#define SETTINGS_STATIC_HANDLER_DEFINE(id, path, get, set, commit, export_fn) \
    static const char handler_path[] = path; \
    static int (*const handler_set)(const char *, size_t, settings_read_cb, void *) = set; \
    static int (*const handler_commit)(void) = commit
