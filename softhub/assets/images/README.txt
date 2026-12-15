These are optional visual preview assets. SoftHub works without them; missing images are simply not shown in Details.

Images are stored relative to this directory. A JSONL record may use values such as:

    desktop_environments/gnome.png
    open_source/gimp.png

The `open_source/` folder contains real screenshots from Wikimedia Commons, official project repositories, or Internet Archive. Keep `open_source/SOURCES_AND_LICENSES.md` with the images and preserve each source, author, and license when redistributing them.

The `desktop_environments/` and `benchmarking/web/` folders were imported from the PkgMate asset set. Their existing files and source notes were preserved. The earlier generated image set was not present in the supplied workspace and is not claimed here.

Do not add an image to a record unless it depicts that exact application or environment. Use a relative path inside `assets/images/`; absolute paths and parent-directory traversal are not supported.
