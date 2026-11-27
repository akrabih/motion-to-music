"""Mac preflight and native Jam launch for sticks or camera input."""
import argparse
import hashlib
import os
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import venv

from prepare_mrt2 import ROOT, UPSTREAM_SHA, prepare


class SetupError(RuntimeError):
    pass


NODE_ARCHIVE = 'node-v22.23.4-darwin-arm64.tar.gz'
NODE_SHA256 = 'c9e1dbc748b33ed2d14f42445191ecaf14c56259c7a9a26d0042c49ec2b66428'


def ensure_node(check=False):
    if shutil.which('node') and shutil.which('npm'):
        return
    cache = Path.home() / 'Library/Caches/motion-to-music'
    node = cache / NODE_ARCHIVE.removesuffix('.tar.gz')
    bin_dir = node / 'bin'
    if not (bin_dir / 'node').is_file() or not (bin_dir / 'npm').is_file():
        if check:
            raise SetupError('Node/npm is missing. Run without --check to install a verified local copy.')
        cache.mkdir(parents=True, exist_ok=True)
        print('Installing Node in the user cache (no Homebrew or administrator access required).', flush=True)
        with tempfile.TemporaryDirectory(prefix='node-download-', dir=cache) as tmp:
            archive = Path(tmp) / NODE_ARCHIVE
            url = 'https://nodejs.org/dist/v22.23.4/' + NODE_ARCHIVE
            with urllib.request.urlopen(url, timeout=60) as response, archive.open('wb') as target:
                shutil.copyfileobj(response, target)
            if hashlib.sha256(archive.read_bytes()).hexdigest() != NODE_SHA256:
                raise SetupError('Node download checksum mismatch; refusing to install.')
            run(['tar', '-xzf', archive, '-C', cache])
    os.environ['PATH'] = str(bin_dir) + os.pathsep + os.environ.get('PATH', '')
    run(['node', '--version'])
    run(['npm', '--version'])


def run(args, cwd=None, env=None):
    print('+ ' + ' '.join(str(a) for a in args), flush=True)
    subprocess.run([str(a) for a in args], cwd=cwd, env=env, check=True)


def preference(key):
    for domain in ('org.motiontomusic.jam', 'com.google.mrt2.jam'):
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
        selected_jam = preference('Jam_ModelPath')
        if selected_jam:
            candidates.append(selected_jam)
    candidates = sorted(set(p.resolve() for p in candidates if p.is_file() and p.suffix == '.mlxfn' and p.with_name(p.stem + '_state.safetensors').is_file()),
                        key=lambda p: ('small' not in str(p).lower(), 'mrt2' not in str(p).lower(), str(p)))
    if not candidates:
        raise SetupError('No exported MRT2 .mlxfn model was found. Set MOTION_MODEL to the model file or its folder.')
    saved_jam = preference('Jam_ModelPath')
    if not model_override and saved_jam and saved_jam.resolve() in candidates:
        return saved_jam.resolve(), resources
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
    build_dir = source / 'build'
    app = build_dir / 'Motion Jam.app'
    cmake_cache = build_dir / 'CMakeCache.txt'
    cached_sdk = ''
    if cmake_cache.is_file():
        cached_sdk = next((line.partition('=')[2] for line in cmake_cache.read_text().splitlines()
                           if line.startswith('CMAKE_OSX_SYSROOT:')), '')
    macos_sdk = os.environ.get('MOTION_MACOS_SDK')
    if not macos_sdk:
        # Keep a working SDK across rebuilds. Xcode upgrades can remove the old path.
        macos_sdk = cached_sdk if cached_sdk and Path(cached_sdk).is_dir() else subprocess.check_output(
            ['xcrun', '--sdk', 'macosx', '--show-sdk-path'], text=True).strip()
    if not Path(macos_sdk).is_dir():
        raise SetupError(f'MacOS SDK folder not found: {macos_sdk}')

    def valid_bundle():
        try:
            info = plistlib.loads((app / 'Contents/Info.plist').read_bytes())
            return ((app / 'Contents/MacOS' / info['CFBundleExecutable']).is_file()
                    and (app / 'Contents/MacOS/mlx.metallib').is_file()
                    and (app / 'Contents/Resources/jam_ui/index.html').is_file())
        except (OSError, ValueError, KeyError):
            return False
    inputs = [ROOT / 'tools/prepare_mrt2.py', ROOT / 'native/MotionWatchBridge.h', ROOT / 'native/MotionWatchBridge.mm']
    fingerprint = hashlib.sha256(
        UPSTREAM_SHA.encode() + macos_sdk.encode() + b''.join(p.read_bytes() for p in inputs)
    ).hexdigest()
    stamp = source / '.motion-jam-build-hash'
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
    run([sys.executable, '-m', 'cmake', '-S', source, '-B', build_dir,
         '-U', 'ACCELERATE_LIBRARY', '-U', 'FOUNDATION_LIB', '-U', 'METAL_LIB', '-U', 'QUARTZ_LIB',
         '-DCMAKE_BUILD_TYPE=Release', '-DCODESIGN_IDENTITY=-', f'-DCMAKE_OSX_SYSROOT={macos_sdk}'], env=build_env)
    run([sys.executable, '-m', 'cmake', '--build', build_dir, '--target', 'deploy_mrt2_jam', '-j', str(min(12, os.cpu_count() or 4))])
    if not valid_bundle():
        raise SetupError('Native build did not produce {}'.format(app))
    run(['codesign', '--verify', '--deep', app])
    stamp.write_text(fingerprint)
    return app


HAND_MODEL_URL = ('https://storage.googleapis.com/mediapipe-models/hand_landmarker/'
                  'hand_landmarker/float16/1/hand_landmarker.task')
HAND_MODEL_SHA256 = 'fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1'
POSE_MODEL_URL = ('https://storage.googleapis.com/mediapipe-models/pose_landmarker/'
                  'pose_landmarker_lite/float16/1/pose_landmarker_lite.task')
POSE_MODEL_SHA256 = '59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a'


def camera_python():
    environment = ROOT / '.camera-venv'
    python = environment / 'bin/python'
    if not python.is_file():
        venv.EnvBuilder(with_pip=True).create(environment)
    requirements = ROOT / 'requirements-camera.txt'
    stamp = environment / '.camera-requirements'
    fingerprint = hashlib.sha256(requirements.read_bytes()).hexdigest()
    if not stamp.is_file() or stamp.read_text() != fingerprint:
        run([python, '-m', 'pip', 'install', '-r', requirements])
        run([python, '-c', 'import bleak, cv2, mediapipe, pygame'])
        stamp.write_text(fingerprint)
    return python


def camera_model(cache, body):
    folder = cache / 'camera'
    folder.mkdir(exist_ok=True)
    url, checksum = (POSE_MODEL_URL, POSE_MODEL_SHA256) if body else (HAND_MODEL_URL, HAND_MODEL_SHA256)
    model = folder / url.rsplit('/', 1)[-1]
    if not model.is_file() or hashlib.sha256(model.read_bytes()).hexdigest() != checksum:
        print('Downloading the MediaPipe tracking model for local inference.', flush=True)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            download = Path(tmp) / model.name
            with urllib.request.urlopen(url, timeout=45) as response, download.open('wb') as target:
                shutil.copyfileobj(response, target)
            if hashlib.sha256(download.read_bytes()).hexdigest() != checksum:
                raise SetupError('MediaPipe model checksum mismatch.')
            download.replace(model)
    return model


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--demo', action='store_true')
    parser.add_argument('--practice', action='store_true', help='Show a guided full-body practice phrase')
    parser.add_argument('--camera', action='store_true', help='Track full-body dancing with the webcam')
    parser.add_argument('--hands', action='store_true', help='Use the saved camera hand instrument instead of body mode')
    parser.add_argument('--no-legs', action='store_true', help='Run body mode without 01 leg-stick Bluetooth')
    parser.add_argument('--camera-index', type=int, default=0, help='Select the camera in camera mode')
    parser.add_argument('--check', action='store_true', help='check prerequisites without building or connecting')
    args = parser.parse_args()
    if args.camera_index < 0:
        parser.error('--camera-index must be nonnegative')
    if not args.camera and (args.camera_index != 0 or args.hands or args.no_legs):
        parser.error('--camera-index, --hands and --no-legs require --camera')
    if args.practice and (not args.camera or args.hands):
        parser.error('--practice requires full-body camera mode')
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
    ensure_node(check=args.check)
    if args.check:
        print('Prerequisites found. Native compilation and hardware still need testing.')
        return 0
    cache = Path.home() / 'Library/Caches/motion-to-music'
    cache.mkdir(parents=True, exist_ok=True)
    print('First launch builds an isolated MRT2 app and may take a long time. Later launches reuse it.', flush=True)
    app = build(cache)
    python = sys.executable
    extra = []
    if args.camera and not args.hands:
        extra.append('--body')
    if args.no_legs:
        extra.append('--no-legs')
    if args.practice:
        extra.append('--practice')
    if args.camera:
        python = camera_python()
        if not args.demo:
            tracking_model = camera_model(cache, body=not args.hands)
            extra.extend(['--tracking-model', tracking_model, '--camera-index', args.camera_index])
    module = 'motion_music.camera.jam' if args.camera else 'motion_music.sticks.jam'
    cmd = [python, '-m', module, '--app', app, '--model', model, '--resources', resources, *extra]
    if args.demo:
        cmd.append('--demo')
    cmd = [str(part) for part in cmd]
    print('+ ' + ' '.join(cmd), flush=True)
    return subprocess.run(cmd, cwd=ROOT).returncode


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
    except (SetupError, subprocess.CalledProcessError, OSError, RuntimeError) as error:
        raise SystemExit('Motion to Music setup stopped: {}'.format(error))
