"""Mac preflight, reproducible native build, and four-watch launch."""
import argparse
import hashlib
import os
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys

from prepare_mrt2 import ROOT, UPSTREAM_SHA, prepare


class SetupError(RuntimeError):
    pass


def run(args, cwd=None, env=None):
    print('+ ' + ' '.join(str(a) for a in args), flush=True)
    subprocess.run([str(a) for a in args], cwd=cwd, env=env, check=True)


def preference(key):
    for domain in ('com.google.mrt2.collider', 'com.google.mrt2.jam'):
        result = subprocess.run(['defaults', 'read', domain, key], text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if result.returncode == 0 and result.stdout.strip():
            return Path(result.stdout.strip()).expanduser()
    return None


def find_assets(model_override=None, resources_override=None):
    home = Path.home()
    base = Path(os.environ.get('MAGENTA_HOME', home / 'Documents/Magenta')) / 'magenta-rt-v2'
    resources = resources_override or preference('MagentaRT_CustomResourcesPath') or base / 'resources'
    resources = resources.expanduser().resolve()
    # Mirror the engine's required tokenizer, encoders and decoder layout.
    if not list(resources.glob('musiccoca*/spm.model')) or not list(resources.glob('musiccoca*/text_encoder.tflite')) or not list(resources.glob('spectrostream/*.mlxfn')):
        raise SetupError('Shared MRT2 assets are missing in {}. Open the installed MRT2 app and finish its resource download, or set MOTION_RESOURCES to its resources folder.'.format(resources))
    if model_override:
        model = model_override.expanduser().resolve()
        candidates = list(model.glob('*.mlxfn')) if model.is_dir() else [model]
    else:
        search = [base / 'models']
        saved = preference('MagentaRT_ModelFolderPath')
        if saved and saved.is_dir():
            search.append(saved)
        candidates = []
        for folder in search:
            candidates.extend(folder.glob('*/*.mlxfn'))
            candidates.extend(folder.glob('*.mlxfn'))
        selected = preference('Collider_ModelPath')
        if selected:
            candidates.append(selected)
        selected_jam = preference('Jam_ModelPath')
        if selected_jam:
            candidates.append(selected_jam)
    candidates = sorted(set(p.resolve() for p in candidates if p.is_file() and p.suffix == '.mlxfn' and p.with_name(p.stem + '_state.safetensors').is_file()),
                        key=lambda p: ('small' not in str(p).lower(), 'mrt2' not in str(p).lower(), str(p)))
    if not candidates:
        raise SetupError('No exported MRT2 .mlxfn model was found. Set MOTION_MODEL to the model file or its folder.')
    return candidates[0], resources



def install_ui_dependencies(source):
    examples = source / 'examples'
    run(['npm', 'install', '--include=optional', '--no-audit', '--no-fund'], cwd=examples)
    # npm can omit a platform's optional native binaries (npm/cli#4828).
    # Resolve versions from the installed parent packages and repair only those
    # matching this machine. Do not delete any user lockfile or node_modules.
    checks = [('rollup', '@rollup/rollup-darwin-arm64'),
              ('@swc/core', '@swc/core-darwin-arm64')]
    for package, native in checks:
        probe = subprocess.run(['node', '-e', 'require(' + repr(package) + ')'], cwd=examples,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if probe.returncode:
            version = subprocess.check_output(
                ['node', '-p', 'require(' + repr(package + '/package.json') + ').version'],
                cwd=examples, text=True).strip()
            run(['npm', 'install', '--no-save', '--package-lock=false', '--include=optional',
                 '--no-audit', '--no-fund', native + '@' + version], cwd=examples)
            run(['node', '-e', 'require(' + repr(package) + ')'], cwd=examples)


def build(cache):
    source = cache / ('mrt2-' + UPSTREAM_SHA[:12])
    marker = source / '.motion-owned'
    if source.exists() and not marker.exists():
        raise SetupError('Refusing to modify unowned cache folder: {}'.format(source))
    if not source.exists():
        source.mkdir(parents=True)
        marker.write_text('Isolated build cache for motion-to-music. No user sources.\n')
        run(['git', 'init', '-q', source])
        run(['git', '-C', source, 'remote', 'add', 'origin', 'https://github.com/magenta/magenta-realtime.git'])
    app = source / 'build/Motion Collider.app'
    def valid_bundle():
        try:
            info = plistlib.loads((app / 'Contents/Info.plist').read_bytes())
            return ((app / 'Contents/MacOS' / info['CFBundleExecutable']).is_file()
                    and (app / 'Contents/MacOS/mlx.metallib').is_file()
                    and (app / 'Contents/Resources/collider_ui/index.html').is_file())
        except (OSError, ValueError, KeyError):
            return False
    inputs = [ROOT / 'tools/prepare_mrt2.py', ROOT / 'native/MotionWatchBridge.h', ROOT / 'native/MotionWatchBridge.mm']
    fingerprint = hashlib.sha256(UPSTREAM_SHA.encode() + b''.join(p.read_bytes() for p in inputs)).hexdigest()
    stamp = source / '.motion-build-hash'
    if valid_bundle() and stamp.exists() and stamp.read_text() == fingerprint:
        run(['codesign', '--verify', '--deep', app])
        return app
    # Restore ONLY this tool's own pinned cache. The installed apps are never edited.
    result = subprocess.run(['git', '-C', source, 'cat-file', '-e', UPSTREAM_SHA],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if result.returncode:
        run(['git', '-C', source, 'fetch', '--depth', '1', 'origin', UPSTREAM_SHA])
    run(['git', '-C', source, 'checkout', '--detach', '--force', UPSTREAM_SHA])
    # Force-checkout with an unchanged HEAD need not refresh modified files.
    run(['git', '-C', source, 'restore', '--source', UPSTREAM_SHA, '--worktree', '.'])
    prepare(source)
    install_ui_dependencies(source)
    build_env = dict(os.environ)
    build_env.pop('MAGENTART_DEVELOPER_ID', None)
    run([sys.executable, '-m', 'cmake', '-S', source, '-B', source / 'build', '-DCMAKE_BUILD_TYPE=Release', '-DCODESIGN_IDENTITY=-'], env=build_env)
    run([sys.executable, '-m', 'cmake', '--build', source / 'build', '--target', 'deploy_mrt2_collider', '-j', '4'])
    if not valid_bundle():
        raise SetupError('Native build did not produce {}'.format(app))
    run(['codesign', '--verify', '--deep', app])
    stamp.write_text(fingerprint)
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--demo', action='store_true')
    parser.add_argument('--check', action='store_true', help='check local prerequisites without building or connecting')
    args = parser.parse_args()
    if platform.system() != 'Darwin' or platform.machine() != 'arm64':
        raise SetupError('Run this command on the Apple Silicon Mac with MRT2 installed, using native ARM Python (not Rosetta).')
    if int(platform.mac_ver()[0].split('.')[0]) < 14:
        raise SetupError('MRT2 requires macOS 14 or later.')
    for tool in ('git', 'xcrun', 'codesign'):
        if not shutil.which(tool):
            raise SetupError('{} is missing. Install Apple developer tools first.'.format(tool))
    # Metal compilation is required by MLX. Detect it before expensive downloads.
    metal = subprocess.run(['xcrun', '--find', 'metal'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if metal.returncode:
        raise SetupError('Apple Metal compiler is unavailable. Install/select Xcode and its Metal toolchain, then rerun this same command.')
    model, resources = find_assets(
        Path(os.environ['MOTION_MODEL']) if os.environ.get('MOTION_MODEL') else None,
        Path(os.environ['MOTION_RESOURCES']) if os.environ.get('MOTION_RESOURCES') else None)
    print('Model: {}\nResources: {}'.format(model, resources), flush=True)
    # Homebrew is used only when Node is missing; the existing node/npm wins.
    if not shutil.which('npm'):
        if args.check or not shutil.which('brew'):
            raise SetupError('Node/npm is missing. Install Node.js (or Homebrew), then rerun.')
        run(['brew', 'install', 'node'])
    if args.check:
        print('Prerequisites found. Native compilation and hardware still need testing.')
        return 0
    cache = Path.home() / 'Library/Caches/motion-to-music'
    cache.mkdir(parents=True, exist_ok=True)
    print('First launch builds an isolated MRT2 app and may take a long time. Later launches reuse it.', flush=True)
    app = build(cache)
    cmd = [sys.executable, '-m', 'motion_music.four_watch', '--app', app,
           '--model', model, '--resources', resources]
    if args.demo:
        cmd.append('--demo')
    run(cmd, cwd=ROOT)
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (SetupError, subprocess.CalledProcessError, OSError, RuntimeError) as error:
        raise SystemExit('Four-watch setup stopped: {}'.format(error))
