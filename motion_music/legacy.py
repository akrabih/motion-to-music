"""Run the two-watch instrument or render a clearly labeled simulated performance."""

import argparse
import json
from pathlib import Path
import time

from helo import positive_seconds
from motion_music.instrument import Instrument
from motion_music.motion import MotionMapper, duo_demo_packet
from motion_music.session import Recorder, render_wav


def export_demo(seconds, directory):
    recorder = Recorder()
    recorder.start(0, "demo (two simulated hands)")
    instrument = Instrument(recorder.event)
    mappers = {hand: MotionMapper() for hand in ("L", "R")}
    for mapper in mappers.values():
        mapper.calibrate(0)
    instrument.setup(0)
    # The demo supplies synthetic selection and forward-gate gestures. The
    # instrument itself has no musical clock and never advances a sequencer.
    for frame in range(int(seconds * 55)):
        now = frame / 55
        for hand, mapper in mappers.items():
            packet = duo_demo_packet(now, hand)
            recorder.sample(now, packet, hand, "simulated-" + hand)
            motion = mapper.update(packet, now)
            instrument.set_available(hand, mapper.calibrated, now)
            instrument.update_motion(hand, motion, now)
    instrument.panic(seconds)
    folder = recorder.stop(seconds, directory)
    session = json.loads((folder / "session.json").read_text())
    render_wav(session, folder / "preview.wav")
    print("Two-hand simulated demo exported to " + str(folder.resolve()))
    return folder


def main():
    parser = argparse.ArgumentParser(description="Motion to Music — left melody, right chords")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--demo", action="store_true", help="start with two clearly labeled simulated hands")
    source.add_argument("--watch", action="store_true", help="scan once and connect both real watches")
    parser.add_argument("--left-name", "--name", dest="left_name", default="M5StickC-IMU-01-L",
                        help="left/melody watch's advertised name (--name is an alias)")
    parser.add_argument("--right-name", default="M5StickC-IMU-01-R",
                        help="right/chord watch's advertised name")
    parser.add_argument("--no-audio", action="store_true", help="MIDI-only operation")
    parser.add_argument("--no-midi", action="store_true")
    parser.add_argument("--audio-device", type=int, help="sounddevice output device index")
    parser.add_argument("--list-audio", action="store_true")
    parser.add_argument("--headless", action="store_true", help="run without a window")
    parser.add_argument("--duration", type=positive_seconds, help="stop after this many seconds")
    parser.add_argument("--render-demo", type=positive_seconds, metavar="SECONDS",
                        help="export a simulated two-hand WAV, MIDI, and sensor CSV without devices")
    parser.add_argument("--render", type=Path, metavar="SESSION_JSON", help="render a recorded session to WAV")
    parser.add_argument("--output", type=Path, default=Path("recordings"))
    parser.add_argument("--screenshot", type=Path, help="save the window when exiting")
    args = parser.parse_args()
    if args.list_audio:
        import sounddevice as sd
        print(sd.query_devices())
        return
    if args.render_demo:
        export_demo(args.render_demo, args.output)
        return
    if args.render:
        session = json.loads(args.render.read_text())
        args.output.mkdir(parents=True, exist_ok=True)
        destination = args.output / (args.render.parent.name + "-render.wav")
        render_wav(session, destination)
        print(destination.resolve())
        return
    if args.headless and not (args.demo or args.watch):
        parser.error("--headless needs --demo or --watch")
    if args.left_name == args.right_name:
        parser.error("--left-name and --right-name must identify different watches")
    from motion_music.runtime import Runtime
    runtime = Runtime(name=args.left_name, right_name=args.right_name,
                      midi_name=None if args.no_midi else "Motion to Music",
                      audio=not args.no_audio, device=args.audio_device)
    window = None
    try:
        if not args.headless:
            from motion_music.dashboard import Dashboard
            window = Dashboard(runtime)
        if args.demo or args.watch:
            runtime.command("demo" if args.demo else "watch")
        started = last_print = time.monotonic()
        print("Two-watch instrument running. Close the window or press Ctrl+C to stop.", flush=True)
        while args.duration is None or time.monotonic() - started < args.duration:
            if window is not None:
                if not window.handle():
                    break
                window.draw()
            elif time.monotonic() - last_print > 1:
                snapshot = runtime.snapshot
                print("{} | {}".format(snapshot.get("source"), snapshot.get("status")), flush=True)
                for hand, name in (("L", "MELODY"), ("R", "CHORDS")):
                    state = snapshot.get("hands", {}).get(hand, {})
                    if state.get("calibrating"):
                        status = "Calibrating; hold this wrist still."
                    elif state.get("calibration_error"):
                        status = state["calibration_error"]
                    elif snapshot.get("source") == "demo":
                        status = "Simulated gestures"
                    else:
                        status = state.get("status", "")
                    print("  {} {} | {} | {:.1f} Hz | selected {} | gate {} | {}".format(
                        hand, name, "READY" if state.get("ready") else "WAITING",
                        state.get("rate", 0), state.get("selected", "—"),
                        "OPEN" if state.get("gate") else "CLOSED", status), flush=True)
                last_print = time.monotonic()
            if not runtime.thread.is_alive():
                raise RuntimeError(runtime.snapshot.get("status", "Instrument engine stopped"))
            time.sleep(1 / 60)
        if args.screenshot and window:
            window.screenshot(args.screenshot)
    except KeyboardInterrupt:
        pass
    finally:
        runtime.close()
        if window is not None:
            window.close()


if __name__ == "__main__":
    main()
