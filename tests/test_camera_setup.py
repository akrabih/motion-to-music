"""Asset discovery covers custom paths, spaces, and incomplete model exports."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
sys.path.insert(0, str(TOOLS))
import launch_camera as setup


class SetupTests(unittest.TestCase):
    def test_existing_node_does_not_download(self):
        with patch.object(setup.shutil, 'which', return_value='/existing/bin/tool'), \
                patch.object(setup.urllib.request, 'urlopen') as download:
            setup.ensure_node()
            download.assert_not_called()

    def test_cached_node_is_used_without_homebrew(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / 'Library/Caches/motion-to-music' / setup.NODE_ARCHIVE.removesuffix('.tar.gz') / 'bin'
            bin_dir.mkdir(parents=True)
            (bin_dir / 'node').touch()
            (bin_dir / 'npm').touch()
            with patch.object(setup.Path, 'home', return_value=root), \
                    patch.object(setup.shutil, 'which', return_value=None), \
                    patch.dict(os.environ), patch.object(setup, 'run') as run, \
                    patch.object(setup.urllib.request, 'urlopen') as download:
                setup.ensure_node(check=True)
                self.assertEqual(os.environ['PATH'].split(os.pathsep)[0], str(bin_dir))
                self.assertEqual(run.call_count, 2)
                download.assert_not_called()

    def test_node_check_never_installs(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(setup.Path, 'home', return_value=Path(tmp)), \
                patch.object(setup.shutil, 'which', return_value=None), \
                patch.object(setup.urllib.request, 'urlopen') as download:
            with self.assertRaises(setup.SetupError):
                setup.ensure_node(check=True)
            download.assert_not_called()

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
            saved = models / 'mrt2_base.mlxfn'
            small = models / 'mrt2_small.mlxfn'
            with patch.object(setup, 'preference', side_effect=lambda key: (
                    models if key == 'MagentaRT_ModelFolderPath' else saved if key == 'Jam_ModelPath' else None)):
                self.assertEqual(setup.find_assets(None, root)[0], saved.resolve())
                self.assertEqual(setup.find_assets(small, root)[0], small.resolve())

    def test_no_destructive_changes_to_unowned_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            (cache / ('mrt2-' + setup.UPSTREAM_SHA[:12])).mkdir()
            with self.assertRaises(setup.SetupError):
                setup.build(cache, sys.executable)

    def test_camera_launcher_uses_the_body_entry_point_in_demo_and_live_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            python = root / 'python'
            app, model, resources = root / 'Jam.app', root / 'mrt2.mlxfn', root / 'resources'
            pose_model = root / 'pose.task'
            common = [str(python), '-m', 'motion_music.camera.jam', '--app', str(app),
                      '--model', str(model), '--resources', str(resources), '--no-legs']
            with (
                patch.object(setup.platform, 'system', return_value='Darwin'),
                patch.object(setup.platform, 'machine', return_value='arm64'),
                patch.object(setup.platform, 'mac_ver', return_value=('14.0', (), 'arm64')),
                patch.object(setup.Path, 'home', return_value=root),
                patch.object(setup.shutil, 'which', return_value='/usr/bin/tool'),
                patch.object(setup, 'find_assets', return_value=(model, resources)),
                patch.object(setup, 'ensure_node'),
                patch.object(setup, 'camera_python', return_value=python),
                patch.object(setup, 'build', return_value=app),
                patch.object(setup, 'camera_model', return_value=pose_model) as download,
                patch.object(setup.subprocess, 'run') as run,
            ):
                run.return_value.returncode = 0
                with patch.object(sys, 'argv', ['launch_camera.py', '--demo', '--practice', '--no-legs']):
                    self.assertEqual(setup.main(), 0)
                run.assert_called_with(common + ['--practice', '--demo'], cwd=setup.ROOT)
                download.assert_not_called()

                with patch.object(sys, 'argv', ['launch_camera.py', '--camera-index', '1', '--no-legs']):
                    self.assertEqual(setup.main(), 0)
                run.assert_called_with(common + ['--tracking-model', str(pose_model), '--camera-index', '1'],
                                       cwd=setup.ROOT)
                download.assert_called_once()


if __name__ == '__main__':
    unittest.main()
