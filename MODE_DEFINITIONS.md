# Shared Mode Definitions

These definitions are the common product contract for SoftHub and the other tools in this toolset. Individual projects may choose which features fit their purpose, but they should not silently change what the three mode names mean.

## Simple Mode

A lightweight, focused interface for the most common tasks. It should resemble a small utility or a straightforward program manager: clear lists, search, a few obvious actions and minimal configuration on screen.

- Prioritize speed, low resource use and ease of understanding.
- Keep advanced controls out of the main workflow.
- Use the same core engine, data, permissions and safety checks as the other modes.
- Do not create a separate implementation of the underlying feature just for Simple Mode.
- Offer a route to the full GUI when the user needs advanced controls.

Simple Mode is intentionally reduced in presentation and workflow complexity, not a different or less trustworthy backend.

## GUI (Full Mode)

The complete graphical interface. It exposes the project's full supported feature set, including advanced controls, detailed information, configuration, organization and visual tools where those features exist.

- This is the reference interface for full graphical functionality.
- Advanced options may be grouped or placed in secondary panels, but should remain discoverable.
- GUI and Simple Mode must call the same application services and core logic wherever they perform the same operation.

## CLI

A command-line interface with the same functional coverage as the full GUI, expressed through commands and text output rather than graphical controls.

- Provide both an interactive command prompt and one-shot commands.
- Command names and arguments should map predictably to GUI actions.
- Details should be requestable directly from an item's name, for example `softhub chromium details`.
- Long-running or sensitive actions must keep confirmation, authentication and safety checks.
- Export and reports should use suitable text formats unless the project has a meaningful CLI-specific format.
- Avoid hidden features that exist only in CLI; the CLI is a complete interface, not a separate product.

## Shared implementation rule

All modes should share the same core services, data model, validation, package or system integrations, configuration and safety boundaries. The modes are different ways to operate one tool, not three independent tools.
