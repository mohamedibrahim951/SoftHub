# SoftHub

SoftHub is a Linux software catalogue, package installer and desktop Program Manager. It can be used through three modes that share the same application core:

- **Simple Mode:** a small, lightweight application manager for everyday browsing, details, installation and launching.
- **GUI (Full Mode):** the complete graphical interface with advanced catalogue filters, multi-selection, source controls, exports, organization and shortcut management.
- **CLI:** the same core functions exposed through terminal commands, including item-first commands such as `chromium details`.

These names have shared definitions intended to be reused across all tools in this ecosystem. Read [`MODE_DEFINITIONS.md`](MODE_DEFINITIONS.md) before designing or changing an interface.

## Run

```bash
./run.sh
```

Select a mode at startup, or start one directly:

```bash
./run.sh --mode simple
./run.sh --mode gui
./run.sh --mode cli
```

Examples:

```bash
./run.sh --mode cli search chromium
./run.sh chromium details
./run.sh chromium install
```

## Project documentation

- [SoftHub documentation and feature guide](softhub/README.md)
- [Shared mode definitions](MODE_DEFINITIONS.md)
- [AI project documentation](AI_DOCS/PROJECT_CONTEXT.md)
- [Developer documentation](DEV_DOCS/DEVELOPMENT.md)
- [Contributing guide](softhub/CONTRIBUTING.md)

## Original assets

The project's existing image and artwork assets are kept in their original files.
