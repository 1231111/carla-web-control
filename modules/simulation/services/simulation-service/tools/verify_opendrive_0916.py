"""Verify the managed OpenDRIVE workflow with an isolated Windows CARLA 0.9.16 engine."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import hashlib
from importlib.metadata import version as package_version
import json
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time

from verify_opendrive_world import XODR, drive, geometry, real_platform
from verify_sensor_algorithm import require, stop_child
from verify_world_dynamics import isolated_port, listener_pids, observe_resources, require_available
from shared.config import RenderProfile


def wait_ue4(carla, child, ports, timeout, report):
    deadline = time.monotonic() + timeout
    observed = {}
    report["engineStartupProbe"] = observed
    while time.monotonic() < deadline:
        require(child.poll() is None, f"Isolated CARLA 0.9.16 exited early: {child.returncode}")
        owners = listener_pids(ports)
        require(not any(pids - {child.pid} for pids in owners.values()), f"Unexpected native listener ownership: {owners}")
        if all(owners.values()):
            try:
                client = carla.Client("127.0.0.1", ports[0])
                client.set_timeout(6.)
                observed["lastPhase"] = "getServerVersion"
                version = client.get_server_version()
                require(version == client.get_client_version() == "0.9.16", f"Unexpected native version: {version}")
                observed["lastPhase"] = "getWorld"
                world = client.get_world()
                observed["lastPhase"] = "getMap"
                observed["map"] = world.get_map().name
                observed["lastPhase"] = "getSnapshot"
                snapshot = world.get_snapshot()
                if snapshot.frame > 0:
                    observed.update(lastPhase="ready", frame=snapshot.frame)
                    return client, world, version
                observed["lastError"] = "world loaded but client has yet to receive a positive frame"
            except (RuntimeError, UnicodeDecodeError) as exc:
                observed["lastError"] = str(exc)
            finally:
                # A failed early subscribe can leave a UE4 client waiting for
                # an obsolete stream token. Reconnect from a fresh instance.
                client = None
        time.sleep(.45)
    raise RuntimeError(f"Isolated CARLA 0.9.16 did not confirm native readiness: {observed}")


def probe_rgb(carla, client, initial, port, report):
    """Identify the native operation after which UE4 stops confirming RPC."""
    report["rgbProbe"] = observations = []
    check_client = carla.Client("127.0.0.1", port)
    check_client.set_timeout(5.)
    client.set_timeout(5.)

    def stage(name, operation):
        item = {"action": name}
        observations.append(item)
        began = time.perf_counter()
        try:
            value = operation()
            current = check_client.get_world()
            settings = current.get_settings()
            item.update(confirmedWorld=str(current.id), snapshotFrame=current.get_snapshot().frame,
                        synchronousMode=settings.synchronous_mode, noRenderingMode=settings.no_rendering_mode,
                        wallMs=round((time.perf_counter() - began) * 1000, 3))
            require(current.id == initial.id and settings.synchronous_mode is False,
                    "Native RGB probe lost the previously verified asynchronous world")
            return value
        except (RuntimeError, TimeoutError, UnicodeDecodeError) as exc:
            item.update(error=f"{type(exc).__name__}: {exc}", wallMs=round((time.perf_counter() - began) * 1000, 3))
            raise

    def show_image(image):
        if not received.is_set():
            frames.append({"frame": image.frame, "width": image.width, "height": image.height})
            received.set()

    stage("before-sensors", lambda: None)
    transform = initial.get_spectator().get_transform()
    library = initial.get_blueprint_library()
    anchor = stage("spawn-spectator-gnss", lambda: initial.spawn_actor(library.find("sensor.other.gnss"), transform))
    blueprint = library.find("sensor.camera.rgb")
    for name, value in {"image_size_x": "1280", "image_size_y": "720", "sensor_tick": "0.05", "fov": "86"}.items():
        blueprint.set_attribute(name, value)
    camera = stage("spawn-attached-native-rgb", lambda: initial.spawn_actor(blueprint, carla.Transform(), attach_to=anchor))
    received, frames = Event(), []
    stage("listen-native-rgb", lambda: camera.listen(show_image))
    stage("wait-for-native-rgb", lambda: require(received.wait(6.), "No real camera frame was received in six seconds"))
    report["rgbProbeImage"] = frames[0]
    stage("stop-native-rgb", camera.stop)
    stage("destroy-native-rgb", camera.destroy)
    stage("destroy-spectator-gnss", anchor.destroy)


def observe_before_activation(carla, port, existing, gateway, expected, report):
    from verify_opendrive_world import binding
    from verify_sensor_algorithm import http

    actual = binding(http(gateway, "/api/engine/session"))
    require(actual == expected, "Verified gateway source changed before submitting activation")
    fresh = carla.Client("127.0.0.1", port)
    evidence = report["nativePreActivation"] = {}
    try:
        for name, client in (("existingClient", existing), ("freshClient", fresh)):
            client.set_timeout(3.)
            result = evidence[name] = {"stage": "get_world"}
            begin = time.perf_counter()
            try:
                world = client.get_world()
                result.update(stage="get_settings", worldId=str(world.id))
                settings = world.get_settings()
                result.update(stage="get_snapshot", synchronousMode=settings.synchronous_mode,
                              noRenderingMode=settings.no_rendering_mode)
                result.update(stage="complete", frame=world.get_snapshot().frame)
            except (RuntimeError, UnicodeDecodeError) as exc:
                result["error"] = str(exc)
            result["wallMs"] = round((time.perf_counter() - begin) * 1000, 3)
    finally:
        existing.set_timeout(25.)
    require(all(item["stage"] == "complete" and item["worldId"] == expected["source"]["worldId"]
                and item["synchronousMode"] is False for item in evidence.values()),
            "Both independent native observations must confirm the current asynchronous world before activation")


def verify(args, report):
    require(sys.platform == "win32" and package_version("carla") == "0.9.16",
            "Use Windows and the CARLA 0.9.16 Python wheel")
    import carla

    root = args.carla_root.resolve(strict=True)
    executable = root / "CarlaUE4/Binaries/Win64/CarlaUE4-Win64-Shipping.exe"
    require(executable.is_file(), f"CARLA 0.9.16 shipping binary unavailable at {executable}")
    ports = tuple(range(args.port, args.port + (3 if args.native_only or args.probe_rgb else 6)))
    require_available(ports)
    with TemporaryDirectory(prefix="aistar-opendrive-0916-", ignore_cleanup_errors=True) as temp, ExitStack() as stack:
        directory = Path(temp)

        def spawn(command, cwd, output_path, env=None):
            with output_path.open("wb") as output:
                child = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=output,
                                         stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
            stack.callback(stop_child, child)
            return child

        report.update(stage="isolated-engine", ports=ports, requestedStartupMap=args.startup_map)
        engine_ports = [f"-carla-streaming-port={ports[1]}", f"-carla-secondary-port={ports[2]}"]
        render = (["-RenderOffScreen", "-norhithread", "-quality-level=Low", "-ResX=640", "-ResY=360",
                   "-benchmark", "-fps=30"] if args.rendered else ["-nullrhi"])
        render.extend(["-nosound", f"-carla-rpc-port={ports[0]}"])
        if args.launcher_profile:
            render = list(RenderProfile("medium", "Medium", 960, 540, 30).engine_args(ports[0]))
        if args.d3d11:
            render.extend(("-d3d11", "-log", "-stdout", "-FullStdOutLogOutput", f"-abslog={directory / 'engine-native.log'}"))
        if args.no_rhi_thread and "-norhithread" not in render:
            render.append("-norhithread")
        report["engineRenderArguments"] = [flag for flag in render if not flag.startswith("-abslog=")]
        live_owners = listener_pids((2000,))[2000]
        if args.startup_map:
            require((root / f"CarlaUE4/Content/Carla/Maps/{args.startup_map}.umap").is_file(),
                    "Selected startup map is not present in the installed package")
        engine = spawn([str(executable), "CarlaUE4", *render, "-unattended", "-SaveToUserDir",
                        f"-UserDir={temp}", *engine_ports], root, directory / "engine.log")
        stop_guard = Event()
        guard = Thread(target=observe_resources, args=(engine, stop_guard, live_owners, report), daemon=True)
        guard.start()
        stack.callback(guard.join, 8.)
        stack.callback(stop_guard.set)
        try:
            client, initial, version = wait_ue4(carla, engine, ports[:3], args.startup_timeout, report)
            require(version == "0.9.16", f"Unexpected native CARLA version: {version}")
            if args.startup_map:
                report["stage"] = "load-lightweight-preflight-map"
                client.set_timeout(15.)
                previous_id = initial.id
                initial = client.load_world(args.startup_map)
                require(initial.id != previous_id and client.get_world().id == initial.id
                        and Path(initial.get_map().name).name == args.startup_map,
                        "CARLA did not confirm the requested isolated fixture map")
                report["startupMapConfirmed"] = {"worldId": str(initial.id), "name": initial.get_map().name}
            if args.probe_rgb:
                report.update(stage="native-camera-probe", engineVersion=version)
                probe_rgb(carla, client, initial, ports[0], report)
                report.update(stage="complete", passed=True)
                return
            report.update(engineVersion=version, oldWorldId=str(initial.id), oldMap=initial.get_map().name,
                          importSha256=hashlib.sha256(XODR).hexdigest(), importBytes=len(XODR))
            settings = initial.get_settings()
            settings.no_rendering_mode = not args.rendered
            initial.apply_settings(settings)
            client.set_timeout(25.)
            if args.native_only:
                report["stage"] = "native-generate"
                began = time.perf_counter()
                generated = client.generate_opendrive_world(XODR.decode("utf-8"))
                report["worldGenerationWallMs"] = round((time.perf_counter() - began) * 1000., 3)
            else:
                report["stage"] = "managed-import-and-generate"
                generated_client = None

                def native_probe(known_client, gateway, expected, case):
                    observe_before_activation(carla, ports[0], known_client, gateway, expected, case)

                def read_generated_world():
                    nonlocal generated_client
                    if generated_client is None:
                        # Confirm the new episode on a native connection that
                        # was never subscribed to the previous world.
                        generated_client = carla.Client("127.0.0.1", ports[0])
                        generated_client.set_timeout(5.)
                        seen = report["generatedNativeReadback"] = {"mode": "freshClient", "stage": "getServerVersion"}
                        server_version = generated_client.get_server_version()
                        require(server_version == generated_client.get_client_version() == "0.9.16",
                                "Generated-world RPC version changed")
                        seen.update(stage="getWorld", serverVersion=server_version)
                        observed = generated_client.get_world()
                        seen.update(stage="getSnapshot", worldId=str(observed.id))
                        frame = observed.get_snapshot().frame
                        require(frame > 0, "No genuine snapshot from the generated world")
                        seen.update(stage="complete", snapshotFrame=frame)
                        return observed
                    return generated_client.get_world()

                generated = real_platform(args, directory, secrets.token_urlsafe(48), client, initial, ports, report,
                                          spawn, native_probe=native_probe, generated_world_reader=read_generated_world)
                client = generated_client
            report["generatedWorldId"] = str(generated.id)
            require(generated.id != initial.id and client.get_world().id == generated.id,
                    "Native engine did not expose the newly returned world")
            require(listener_pids(ports[:3]) == {port: {engine.pid} for port in ports[:3]},
                    "Isolated native listener ownership changed")
            report["stage"] = "native-waypoints"
            report["geometry"] = geometry(carla, generated)
            require(report["geometry"]["sourceSha256"] == report["importSha256"], "Native source digest differs from the fixture")
            report["stage"] = "native-drive"
            report["egoDrive"] = drive(carla, generated)
            report.update(stage="complete", passed=True)
        except Exception:
            report["engineExitCodeBeforeCleanup"] = engine.poll()
            report["engineListenersBeforeCleanup"] = {port: sorted(owners) for port, owners in listener_pids(ports[:3]).items()}
            for name in ("engine", "engine-native", "gateway", "management"):
                path = directory / f"{name}.log"
                if path.exists():
                    with path.open("rb") as stream:
                        stream.seek(max(0, path.stat().st_size - 4096))
                        report[name + "LogTail"] = stream.read().decode("utf-8", errors="replace")
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--carla-root", type=Path, required=True)
    parser.add_argument("--port", type=isolated_port, default=24870)
    parser.add_argument("--startup-timeout", type=int, choices=range(15, 181), metavar="[15-180]", default=60)
    parser.add_argument("--output", type=Path, help="write JSON directly, independent of CARLA client console output")
    parser.add_argument("--native-only", action="store_true", help="distinguish native generation from platform camera startup")
    parser.add_argument("--rendered", action="store_true", help="use Low/RenderOffScreen and verify actual gateway camera frames")
    parser.add_argument("--d3d11", action="store_true", help="diagnose rendered startup using Direct3D 11 and native log output")
    parser.add_argument("--launcher-profile", action="store_true", help="use one-click launcher's Medium 960x540 profile for comparison")
    parser.add_argument("--no-rhi-thread", action="store_true", help="disable the separate render hardware interface thread")
    parser.add_argument("--probe-rgb", action="store_true", help="isolate native camera spawn and subscription without platform services")
    parser.add_argument("--verify-managed-run", action="store_true", help="verify the existing Run lifecycle and native camera archive")
    parser.add_argument("--startup-map", choices=("Town01_Opt", "Town01"), help="load a smaller packaged map after isolated engine startup")
    parser.set_defaults(verify_gateway_spawn=True)
    args = parser.parse_args()
    if args.rendered and args.native_only:
        parser.error("--rendered verifies the managed path and cannot be combined with --native-only")
    if args.d3d11 and not args.rendered:
        parser.error("--d3d11 requires --rendered")
    if args.launcher_profile and not args.rendered:
        parser.error("--launcher-profile requires --rendered")
    if (args.probe_rgb or args.no_rhi_thread) and not args.rendered:
        parser.error("--probe-rgb and --no-rhi-thread require --rendered")
    if args.verify_managed_run and (args.native_only or args.probe_rgb):
        parser.error("--verify-managed-run requires the gateway and management services")
    report = {"schemaVersion": "1.0", "targetVersion": "0.9.16", "scope": "Isolated OpenDRIVE management, gateway and native engine",
              "rendering": ("Medium" if args.launcher_profile else "Low") + "/RenderOffScreen" if args.rendered else "NullRHI",
              "explicitD3d11": args.d3d11,
              "managed": not (args.native_only or args.probe_rgb), "passed": False}
    try:
        verify(args, report)
    except Exception as exc:
        report.update(error=f"{type(exc).__name__}: {exc}")
    evidence = json.dumps(report, ensure_ascii=True, allow_nan=False, indent=2) + "\n"
    if args.output is None:
        print(evidence, end="")
    else:
        args.output.write_text(evidence, encoding="utf-8")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
