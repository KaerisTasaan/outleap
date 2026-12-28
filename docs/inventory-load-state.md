# Inventory load state

This page states why this fork changes `inventory.get_load_state`.

## Why this change exists

Original `inventory.get_load_state` returns the viewer `getLoadState` reply. That reply reports `inventory_fetch_started`, `inventory_fetch_in_progress`, and `inventory_fetch_completed`.

Original `inventory_fetch_completed` can be true while user Inventory folders remain unloaded. A caller cannot see loaded counts or whether a folder fetch is active.

## Required behavior

`inventory.get_load_state` keeps its current inputs and returns the viewer reply.

A call with no `folder_id` and no `item_id` stays a read.

The reply includes every `user_inventory` field that `getLoadState` returns, including loaded item count, loaded folder count, folder fetch active, queued folder fetch count, in-flight fetch count, and unknown-version folder count.

`inventory_fetch_completed` is true only when user Inventory is complete.
