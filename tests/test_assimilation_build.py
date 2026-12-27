"""Exercise the build entry point and replacement policy without running a model."""

from __future__ import annotations

import subprocess
import unittest
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import compile as driver
from build_scripts import assimilation as da
from build_scripts import model
from build_scripts.config import load_config, workspace_paths


def write(path: Path, data: bytes = b"fixture") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


class AssimilationBuildTest(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name).resolve()
        self.root = self.base / "model"
        self.workspace = workspace_paths(self.root)
        self.config_file = self.base / "wrf.toml"
        self.config_file.write_text('workspace_root = "model"\n')
        self.config = load_config(self.config_file)
        self.calls = []
        self.fail = None
        patches = ExitStack()
        self.addCleanup(patches.close)
        patches.enter_context(patch.object(driver, "load_config", return_value=self.config))
        patches.enter_context(patch.object(driver, "create_gcc_wrapper", return_value=self.base / "bin"))
        for step in (
            "require_source_version",
            "build_dependencies",
            "build_wgrib2",
            "download_geog",
            "verify_executables",
        ):
            patches.enter_context(patch.object(driver, step))
        patches.enter_context(patch.object(driver, "build_model", side_effect=self.model))
        patches.enter_context(patch.object(da, "run", side_effect=self.install))
        patches.enter_context(patch.object(da, "verify_diagnostics"))
        patches.enter_context(patch("builtins.print"))

    def model(self, *args):
        self.calls.append("WRF")
        write(self.root / "WRF/main/wrf.exe")

    def install(self, command, *, log_path):
        installer, workspace, destination = command
        self.assertEqual(workspace, self.root)
        native = installer.name == "build_wrfda.sh"
        component = "WRFDA" if native else "WRFDA+"
        self.calls.append(component)
        stage = destination.parent if native else destination
        if native:
            write(destination / "build-da.log", b"compiler output")
            write(destination / "inc/foo")
            (destination / "foo").symlink_to(destination / "inc/foo")
        else:
            self.assertEqual(installer.name, "build_wrfda_plus.sh")
            self.assertTrue((stage / "WRFDA/var/build/da_update_bc.exe").is_file())
        if self.fail == component:
            raise subprocess.CalledProcessError(1, command)
        for name in (*da.PROGRAMS, *da.RESOURCES):
            if Path(name).parts[0] != component:
                continue
            path = stage / name
            write(path, b"WRF_D01_ABSORPTION" if name == "WRFDA+/bin/wrf.exe" else b"pass")
            if name in da.PROGRAMS:
                path.chmod(0o755)

    def previous(self):
        for name in da.COMPONENTS:
            write(self.root / name / "existing", b"previous")

    def assert_previous(self):
        for name in da.COMPONENTS:
            self.assertEqual((self.root / name / "existing").read_bytes(), b"previous")
        self.assertFalse(list(self.root.glob(".da-*")))

    def test_default_entry_point_installs_both_in_order(self):
        driver.compile_workspace()
        self.assertEqual(self.calls, ["WRF", "WRFDA", "WRFDA+"])
        da.verify_assimilation(self.root, True)
        self.assertEqual((self.root / "WRFDA/foo").read_bytes(), b"fixture")
        self.assertFalse((self.root / "WRFDA/foo").readlink().is_absolute())
        self.assertFalse(list(self.workspace.build.glob("previous-assimilation-*")))

    def test_rebuild_preserves_prior_pair(self):
        self.previous()
        driver.compile_workspace()
        (backup,) = self.workspace.build.glob("previous-assimilation-*")
        for name in da.COMPONENTS:
            self.assertEqual((backup / name / "existing").read_bytes(), b"previous")
        da.verify_assimilation(self.root, True)

    def test_failed_native_or_coupled_build_keeps_previous_pair_and_logs(self):
        self.previous()
        for self.fail in da.COMPONENTS:
            with self.subTest(component=self.fail), self.assertRaises(subprocess.CalledProcessError):
                driver.compile_workspace()
            self.assert_previous()
            self.assertEqual((self.workspace.logs / "build-da.log").read_bytes(), b"compiler output")

    def test_final_verification_failure_restores_both(self):
        self.previous()
        with patch.object(da, "verify_assimilation", side_effect=[None, RuntimeError("failed verification")]):
            with self.assertRaisesRegex(RuntimeError, "failed verification"):
                driver.compile_workspace()
        self.assert_previous()

    def test_refuses_to_overwrite_linked_installation(self):
        (self.root / "WRFDA").mkdir(parents=True)
        (self.root / "WRFDA+").symlink_to(self.base)
        with self.assertRaisesRegex(RuntimeError, "linked"):
            driver.compile_workspace()
        self.assertTrue((self.root / "WRFDA+").is_symlink())

    def test_rejects_missing_resources_and_wrong_coupled_binary(self):
        driver.compile_workspace()
        for name in (
            "WRFDA/var/run/be.dat.cv3",
            "WRFDA+/wrfda_plus/channels.py",
            "WRFDA/var/build/da_update_bc.exe",
            "WRFDA+/bin/wrf.exe",
        ):
            path = self.root / name
            original = path.read_bytes()
            path.write_bytes(b"ordinary WRF" if name.endswith("/wrf.exe") else b"")
            with self.subTest(name=name), self.assertRaises(RuntimeError):
                da.verify_assimilation(self.root, True)
            path.write_bytes(original)

    def test_incremental_build_refreshes_boundary_compile_commands(self):
        self.config.diagnostics = False
        wrf = self.workspace.wrf
        obj = wrf / "dyn_em/module_bc_em.o"
        source = obj.with_suffix(".F")
        write(source)
        write(wrf / "configure.wrf", b"configuration")
        for enabled in (True, False):
            write(obj)
            self.config.assimilation = enabled
            with (
                self.subTest(assimilation=enabled),
                patch.object(model, "clone_repo"),
                patch.object(model, "prepare_diagnostics"),
                patch.object(model, "run_with_input"),
                patch.object(model, "run", side_effect=RuntimeError("compile invoked")),
                self.assertRaisesRegex(RuntimeError, "compile invoked"),
            ):
                model.build_model(self.config, self.workspace, {}, self.workspace.logs / "compile.log")
            self.assertEqual(obj.exists(), not enabled)
            self.assertEqual(source.read_bytes(), b"fixture")

    def test_explicit_base_only_build(self):
        self.config.assimilation = False
        driver.compile_workspace()
        self.assertEqual(self.calls, ["WRF"])

    def test_invalid_or_unsupported_config_fails_before_build(self):
        for extra in ('[build]\nassimilation = "true"', '[versions]\nwrf = "4.7.0"'):
            self.config_file.write_text('workspace_root = "model"\n' + extra)
            with self.assertRaisesRegex(ValueError, "assimilation"):
                load_config(self.config_file)
