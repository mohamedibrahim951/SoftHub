# Catalogue Guide

This guide covers the data that Package Installer reads. The validator and loader in `core/` are authoritative if implementation changes.

## File format

- Catalogue files are `data/*.jsonl` directly inside `data/`; nested folders and ordinary `.json` files are not loaded.
- Each non-empty line is one UTF-8 JSON object.
- The filename (without `.jsonl`) is the category slug; every record's `category` must match it.
- Record `id` values must be unique across all catalogue files.

## Required fields

| Field | Meaning |
|---|---|
| `schema_version` | Supported schema integer; currently `1`. |
| `id` | Unique lowercase identifier using letters, digits, `_` or `-`. |
| `name` | Non-empty application name. |
| `category` | Must match the JSONL filename. |
| `weight` | `low`, `mid`, `heavy` or `very_heavy`. |
| `install_sources` | Object describing available installation sources; `{}` is allowed for browse-only records. |

## Common optional fields

- `subcategory`: lowercase slug using letters, digits and underscores.
- `description`, `license`, `interface`: short description, license and one of `gui`, `tui`, `cli`, `web`.
- `details.long_description`: longer details text.
- `details.min` and `details.recommended`: `ram`, `cpu`, `gpu` and `disk` requirement strings. Use `Any` when no meaningful requirement is known; do not guess.
- `image`: relative image filename under `assets/images/`.
- `alt_versions`: list of named alternative versions, optionally with their own details and sources.

Only fields supported by the current UI/editor should be added. The catalogue editor may rebuild records from its form and discard unsupported custom metadata.

## Installation sources

**Automatically supported backends:**

- `apt`
- `dnf`
- `pacman`
- `github`, only when it includes a usable manager-specific command block for APT, DNF or Pacman.

Other source types can be documented and displayed, but are not automatically executed by the installer in this version. These include `deb`, `rpm`, `flatpak`, `snap`, `appimage`, `aur`, `git`, `source`, `url`, `manual` and `archive`.

APT/DNF/Pacman blocks use a package name and a non-empty `commands` list. A GitHub repository or download URL alone is not enough to make a record installable. A record with no supported usable command remains visible but cannot be installed.

The details view can show commands for multiple sources, but showing a command does not mean SoftHub will execute it. Only supported backend flows may run installation commands after user confirmation and authentication. Verify every command against a trusted project or distribution source before adding it.

## Hardware fields and filters

- `weight` powers the Hardware Class filter; it is catalogue classification, not live hardware detection or benchmarking.
- The RAM filter reads `details.min.ram`. Use clear values such as `2GB` or `2048MB`; a number without a unit means MB. Unknown or unparseable values remain visible.
- If all four minimum requirements (`ram`, `cpu`, `gpu`, `disk`) are `Any`, the record is treated as Lightweight by the application.
- Keep requirements meaningful and sourced; do not use download size as a hardware requirement.

## Add or edit a record

1. Choose the correct existing category file.
2. Search all catalogue files for duplicate IDs and package identities.
3. Verify the application's purpose, license, package names and source commands.
4. Add or edit one JSON object while preserving the file's JSONL format.
5. Validate the record with `core.data_validator.validate_record(record, category)`.
6. Run the catalogue checker and test that the record loads correctly:

```bash
python3 issues_test.py --check
python3 -m unittest discover -s tests -v
```

Do not invent package names, sizes, dependencies, requirements or commands. Use browse-only records when a trustworthy install route is unavailable.
