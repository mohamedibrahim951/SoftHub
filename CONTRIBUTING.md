# Contributing to SoftHub

Thank you for your interest in contributing to SoftHub.

There are two main ways to contribute:

1. **Catalogue Contributions** — Add new applications or improve existing catalogue records.
2. **SoftHub Development** — Improve the application itself, fix bugs, or add features.

Choose the section that matches the type of contribution you want to make.

---

## 1. Catalogue Contributions

You can contribute to the SoftHub software catalogue without modifying the main application.

The catalogue uses JSONL files, where each non-empty line represents one application record.

### Using the Catalogue Builder

SoftHub provides a separate graphical tool for managing catalogue records.

From the repository root, run:

```bash
cd softhub
python3 data/builder.py
```

The Builder allows you to:

- Add new applications.
- Edit existing application records.
- Remove applications.
- Manage categories and subcategories.
- Configure installation sources.
- Manage alternative versions and hardware requirements.

### Before Editing

Read the catalogue guide:

`DEV_DOCS/CATALOGUE.md`

It explains the JSONL format and the supported catalogue fields.

**Important:** The Builder may not preserve every custom metadata field in existing records. Check the catalogue guide before editing records that contain additional metadata.

### Catalogue Contribution Guidelines

- Use accurate application names and descriptions.
- Provide reliable installation information.
- Do not add untrusted installation commands.
- Keep records consistent with the existing catalogue format.
- Avoid duplicate application entries.
- Check your changes before submitting them.

---

## 2. SoftHub Development

If you want to work on the application itself, start by understanding its structure and development requirements.

### Read the Documentation

Before making changes, review:

- `DEV_DOCS/DEVELOPMENT.md` — Development setup, tests and release information.
- `DEV_DOCS/CATALOGUE.md` — Catalogue structure and data handling.
- `AI_DOCS/PROJECT_CONTEXT.md` — Project architecture, current limitations and safe change rules.

### Development Requirements

SoftHub uses:

- Python 3.9 or newer.
- GTK 4.
- PyGObject.
- A supported Linux package manager for installation features.

Refer to the README for distribution-specific installation commands.

### Run SoftHub

From the repository root:

```bash
cd softhub
python3 softhub.py
```

### Run Tests

From the repository root:

```bash
cd softhub
python3 -m unittest discover -s tests -v
```

### Development Guidelines

- Follow the existing project structure.
- Keep changes focused and consistent with the current architecture.
- Avoid changing unrelated features.
- Preserve compatibility with the supported package managers.
- Consider the behavior of both Package Installer and Program Manager.
- Update documentation when a change affects user instructions or development procedures.
- Add or update tests when appropriate.

---

## 3. Submitting Your Contribution

Before submitting your changes:

1. Review the files you modified.
2. Test the affected functionality.
3. Run the available tests when appropriate.
4. Update relevant documentation.
5. Make sure your contribution does not include unrelated files or temporary build output.

When submitting a Pull Request:

- Explain what you changed.
- Explain why the change is useful.
- Mention any related issues.
- Include screenshots when they help explain a UI change.
- Clearly mention anything that has not been tested.

Keep contributions focused and provide enough information for maintainers to review them.

---

## 4. Need Help?

If you are unsure where to start:

- For catalogue questions, read `DEV_DOCS/CATALOGUE.md`.
- For development questions, read `DEV_DOCS/DEVELOPMENT.md`.
- For project architecture and limitations, read `AI_DOCS/PROJECT_CONTEXT.md`.

You can also open an issue to discuss a proposed change before working on it.

Thank you for helping improve SoftHub.
