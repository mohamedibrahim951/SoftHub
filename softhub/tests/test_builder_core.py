import tempfile
import unittest
from pathlib import Path

from data.builder_core import LAYOUT_FILE, layout_path, load_layout, save_layout, visible_order


class LayoutTests(unittest.TestCase):
    def _data_dir(self, folder):
        data_dir = Path(folder) / "data"
        data_dir.mkdir()
        return data_dir

    def test_defaults_follow_catalogue_order_and_all_items_are_visible(self):
        catalog = {
            "graphics": [
                {"id": "blender", "subcategory": "3d_creation"},
                {"id": "gimp", "subcategory": "image_editing"},
            ],
            "office": [{"id": "libreoffice", "subcategory": "suites"}],
        }
        with tempfile.TemporaryDirectory() as folder:
            data_dir = self._data_dir(folder)
            layout = load_layout(data_dir, catalog)
        self.assertEqual(visible_order(layout, "categories"), ["graphics", "office"])
        self.assertEqual(visible_order(layout, "packages", "graphics"), ["blender", "gimp"])
        self.assertEqual(visible_order(layout, "subcategories", "graphics"), ["3d_creation", "image_editing"])

    def test_saved_visibility_and_order_are_preserved(self):
        catalog = {
            "graphics": [
                {"id": "blender", "subcategory": "3d_creation"},
                {"id": "gimp", "subcategory": "image_editing"},
            ],
            "office": [{"id": "libreoffice", "subcategory": "suites"}],
        }
        with tempfile.TemporaryDirectory() as folder:
            data_dir = self._data_dir(folder)
            layout = load_layout(data_dir, catalog)
            layout["categories"][0], layout["categories"][1] = layout["categories"][1], layout["categories"][0]
            for index, item in enumerate(layout["categories"]):
                item["order"] = index
                item["raise"] = len(layout["categories"]) - index
            layout["packages"]["graphics"][0]["visible"] = False
            save_layout(data_dir, layout)
            restored = load_layout(data_dir, catalog)
            self.assertEqual(layout_path(data_dir).name, LAYOUT_FILE)
            self.assertEqual(layout_path(data_dir).parent, data_dir.parent)
        self.assertEqual(visible_order(restored, "categories"), ["office", "graphics"])
        self.assertEqual(visible_order(restored, "packages", "graphics"), ["gimp"])

    def test_new_catalog_items_are_added_to_existing_layout(self):
        catalog = {"graphics": [{"id": "blender", "subcategory": "3d_creation"}]}
        with tempfile.TemporaryDirectory() as folder:
            data_dir = self._data_dir(folder)
            save_layout(data_dir, load_layout(data_dir, catalog))
            expanded = {"graphics": catalog["graphics"] + [{"id": "gimp", "subcategory": "image_editing"}]}
            restored = load_layout(data_dir, expanded)
        self.assertEqual(visible_order(restored, "packages", "graphics"), ["blender", "gimp"])

    def test_raise_rank_puts_start_kit_first_and_accessibility_last(self):
        catalog = {
            "accessibility": [{"id": "orca"}],
            "graphics": [{"id": "gimp"}],
            "start_kit": [{"id": "firefox"}],
        }
        with tempfile.TemporaryDirectory() as folder:
            data_dir = self._data_dir(folder)
            layout = load_layout(data_dir, catalog)
            by_name = {item["name"]: item for item in layout["categories"]}
            by_name["start_kit"]["raise"] = 100
            by_name["accessibility"]["raise"] = -100
            save_layout(data_dir, layout)
            restored = load_layout(data_dir, catalog)

        self.assertEqual(visible_order(restored, "categories"), ["start_kit", "graphics", "accessibility"])
        self.assertEqual(restored["categories"][0]["raise"], 3)
        self.assertEqual(restored["categories"][-1]["raise"], 1)

    def test_pinned_categories_are_ordered_before_unpinned_categories(self):
        catalog = {
            "graphics": [{"id": "gimp"}],
            "start_kit": [{"id": "firefox"}],
            "accessibility": [{"id": "orca"}],
        }
        with tempfile.TemporaryDirectory() as folder:
            data_dir = self._data_dir(folder)
            layout = load_layout(data_dir, catalog)
            next(item for item in layout["categories"] if item["name"] == "accessibility")["pin"] = True
            save_layout(data_dir, layout)
            restored = load_layout(data_dir, catalog)
        self.assertEqual(visible_order(restored, "categories")[0], "accessibility")


if __name__ == "__main__":
    unittest.main()
