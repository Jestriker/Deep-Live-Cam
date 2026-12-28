"""Persist live controls without touching a camera or the user's settings file."""
import json
import os
import unittest
from unittest.mock import mock_open, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

import modules.globals as settings
from modules import ui


class SettingsPersistenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.enterContext(patch.dict(vars(settings)))
        settings.preferred_camera_name = ""
        settings.opacity = 1.0
        settings.sharpness = 0.0
        self.enterContext(patch.object(ui, "update_status"))

    def window(self, camera_lists):
        self.enterContext(patch.object(ui, "load_switch_states"))
        self.enterContext(patch.object(ui, "get_available_cameras", side_effect=camera_lists))
        window = ui.MainWindow(lambda: None, lambda: None)
        self.addCleanup(window.deleteLater)
        return window

    def written_state(self, opened):
        content = "".join(call.args[0] for call in opened().write.call_args_list)
        return json.loads(content) if content else {}

    def test_restores_camera_by_name_when_enumeration_order_changes(self):
        settings.preferred_camera_name = "Brio 500"
        with patch.object(ui, "save_switch_states") as save:
            window = self.window([
                ([4, 9], ["Capture card", "Brio 500"]),
                ([9, 4], ["Brio 500", "Capture card"]),
            ])
            self.assertEqual(window.cb_camera.currentText(), "Brio 500")
            window._refresh_cameras()
            self.assertEqual(window.cb_camera.currentText(), "Brio 500")
            self.assertEqual(window._camera_indices[window.cb_camera.currentIndex()], 9)
            save.assert_not_called()

    def test_deliberate_camera_selection_is_saved(self):
        with patch("builtins.open", mock_open()) as opened:
            window = self.window([([4, 9], ["Capture card", "Brio 500"])])
            window.cb_camera.setCurrentText("Brio 500")
            self.assertEqual(settings.preferred_camera_name, "Brio 500")
            self.assertEqual(self.written_state(opened).get("preferred_camera_name"), "Brio 500")

    def test_temporarily_missing_camera_does_not_overwrite_preference(self):
        settings.preferred_camera_name = "Brio 500"
        with patch.object(ui, "save_switch_states") as save:
            window = self.window([
                ([4], ["Capture card"]),
                ([], ["No cameras found"]),
                ([4, 9], ["Capture card", "Brio 500"]),
            ])
            window._refresh_cameras()
            self.assertFalse(window.btn_live.isEnabled())
            self.assertEqual(settings.preferred_camera_name, "Brio 500")
            window._refresh_cameras()
            self.assertEqual(window.cb_camera.currentText(), "Brio 500")
            save.assert_not_called()

    def test_settings_round_trip(self):
        settings.preferred_camera_name = "Brio 500"
        settings.opacity = 0.65
        settings.sharpness = 1.2
        with patch("builtins.open", mock_open()) as opened:
            ui.save_switch_states()
            saved = self.written_state(opened)
        self.assertEqual(saved.get("preferred_camera_name"), "Brio 500")
        self.assertEqual(saved.get("opacity"), 0.65)
        self.assertEqual(saved.get("sharpness"), 1.2)
        settings.preferred_camera_name = "Other camera"
        settings.opacity = 1.0
        settings.sharpness = 0.0
        with patch("builtins.open", mock_open(read_data=json.dumps(saved))):
            ui.load_switch_states()
        self.assertEqual(settings.preferred_camera_name, "Brio 500")
        self.assertEqual(settings.opacity, 0.65)
        self.assertEqual(settings.sharpness, 1.2)

    def test_missing_or_invalid_fields_restore_original_defaults(self):
        cases = [
            {},
            {"preferred_camera_name": 3, "opacity": -0.1, "sharpness": 5.1},
            {"preferred_camera_name": None, "opacity": 1.1, "sharpness": -0.1},
            {"preferred_camera_name": [], "opacity": True, "sharpness": False},
            {"preferred_camera_name": {}, "opacity": float("nan"), "sharpness": float("inf")},
        ]
        for state in cases:
            with self.subTest(state=state):
                settings.preferred_camera_name = "Old camera"
                settings.opacity = 0.4
                settings.sharpness = 2.0
                with patch("builtins.open", mock_open(read_data=json.dumps(state))):
                    ui.load_switch_states()
                self.assertEqual(settings.preferred_camera_name, "")
                self.assertEqual(settings.opacity, 1.0)
                self.assertEqual(settings.sharpness, 0.0)

    def test_slider_changes_save_the_selected_values(self):
        with patch("builtins.open", mock_open()) as opened:
            window = self.window([([], ["No cameras found"])])
            window.s_transparency.setValue(37)
            self.assertEqual(self.written_state(opened).get("opacity"), 0.37)
            opened().write.reset_mock()
            window.s_sharpness.setValue(14)
            saved = self.written_state(opened)
            self.assertEqual(saved.get("opacity"), 0.37)
            self.assertEqual(saved.get("sharpness"), 1.4)


if __name__ == "__main__":
    unittest.main()
