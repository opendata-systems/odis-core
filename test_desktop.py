import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


@unittest.skipUnless(os.getenv('ODIS_GUI_TEST') == '1', 'Requires Tk and display')
class Window(unittest.TestCase):
    def test_import_preview_and_history(self):
        import desktop
        root = desktop.tk.Tk()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as tmp, patch('odis.generate') as generate:
            view = desktop.Review(root, Path(tmp))
            sample = Path(tmp) / 'example.txt'
            sample.write_text('Sample source', encoding='utf8')
            with patch('desktop.filedialog.askopenfilename', return_value=str(sample)):
                view.pick()
            view.notes.selection_set(0)
            view.model.insert(0, 'demo')
            view.preview()
            root.update_idletasks()
            self.assertIn('Sample source', view.output.get('1.0', 'end'))
            self.assertIn('Plan 1', view.output.get('1.0', 'end'))
            view.history()
            self.assertIn('No recorded runs', view.output.get('1.0', 'end'))
            generate.assert_not_called()
