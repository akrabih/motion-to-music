"""Asset discovery covers custom paths, spaces, and incomplete model exports."""
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
sys.path.insert(0, str(TOOLS))
import launch_four_watch as setup


class SetupTests(unittest.TestCase):
    def test_explicit_paths_and_model_state_sidecar(self):
        with tempfile.TemporaryDirectory(prefix='motion space ') as tmp:
            root = Path(tmp)
            resources = root / 'shared resources'
            (resources / 'musiccoca').mkdir(parents=True)
            (resources / 'spectrostream').mkdir()
            (resources / 'musiccoca/spm.model').touch()
            (resources / 'musiccoca/text_encoder.tflite').touch()
            (resources / 'spectrostream/decoder.mlxfn').touch()
            model = root / 'mrt2_small.mlxfn'
            model.touch()
            with self.assertRaises(setup.SetupError):
                setup.find_assets(model, resources)
            (root / 'mrt2_small_state.safetensors').touch()
            self.assertEqual(setup.find_assets(model, resources), (model.resolve(), resources.resolve()))

    def test_small_model_preferred_and_saved_path_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('musiccoca', 'spectrostream'):
                (root / name).mkdir()
            for f in ('musiccoca/spm.model', 'musiccoca/text_encoder.tflite', 'spectrostream/decoder.mlxfn'):
                (root / f).touch()
            models = root / 'custom models'
            models.mkdir()
            for name in ('mrt2_base', 'mrt2_small'):
                (models / (name + '.mlxfn')).touch()
                (models / (name + '_state.safetensors')).touch()
            with patch.object(setup, 'preference', side_effect=lambda key: models if key == 'MagentaRT_ModelFolderPath' else None):
                self.assertEqual(setup.find_assets(None, root)[0].stem, 'mrt2_small')

    def test_no_destructive_changes_to_unowned_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            (cache / ('mrt2-' + setup.UPSTREAM_SHA[:12])).mkdir()
            with self.assertRaises(setup.SetupError):
                setup.build(cache)


if __name__ == '__main__':
    unittest.main()
