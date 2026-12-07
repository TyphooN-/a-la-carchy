# Supersonic music widget

This optional Omarchy bar widget is separate from the A La Carchy Rust checklist. It exposes metadata and basic playback controls from the reviewed native `omarchy.supersonic` source. It does **not** expose a library popup, right-click search or selected-track/album playback.

`native_delivery.py` accepts one exact five-file source snapshot. It preserves the service, request component and helper bytes, and adapts only the widget module name and manifest identity to `alacarchy.supersonic`. The manifest uses `derivedFrom`, not `clonedFrom`; this does not redirect the global MPRIS service. Neither newer source nor legacy popup code is an automatic substitute for the pinned snapshot.

## Inspect in a private fixture

Choose a private review directory, not an installed or live plugin path. `--source` must point at the reviewed `shell/plugins/supersonic` snapshot:

```sh
python3 -I -B extras/supersonic/stage_plugin.py \
  --source /path/to/reviewed/omarchy/shell/plugins/supersonic \
  /path/to/private-review/alacarchy.supersonic
```

With an explicit `--shell` path, the standalone stager also provides `--check-enabled`, `--check-disabled`, `--enable` and `--disable`. Use a copy of `shell.json` for testing. Enable replaces one stock `omarchy.media` entry in place or adds an entry without removing unrelated widgets. Disable restores the saved entry or removes the added one and leaves staged files intact. Updating the real layout or placing files in the live plugin directory can hot-reload the shell; that is a separate activation step after acceptance.

Missing or changed canonical source, malformed layouts and unrecognized plugin files are refused. Existing hash-owned targets are not overwritten. A legacy target is not silently reclassified as canonical. Atomic no-replace publication protects a new target, not its ancestors from unrelated concurrent edits. Review exact preimages and preserve backups before using this outside a fixture.

## Verification

```sh
ALACARCHY_CANONICAL_SUPERSONIC_SOURCE=/path/to/reviewed/omarchy/shell/plugins/supersonic \
  python3 -I -B tests/supersonic-native-delivery.py
```

This covers standalone packaging, source/target admission and an isolated enable/disable round trip. It is not live shell playback, guarded installation or visual acceptance. The legacy IPC/QML fixtures remain for the old bounded transport baseline; see [the historical guide](https://github.com/TyphooN-/a-la-carchy/blob/72594d2ee95166273e28b146092cb05d8d212c35/extras/supersonic/README.md) and [design notes](DESIGN.md). Do not use the old menu or expect its search controls in the canonical widget.
