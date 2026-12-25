"""Bake device policy: GPU only when Cycles has an enabled device and the part is worth it."""

import importlib.util
import logging
import os
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))


def load_devices():
    # Load the policy without importing the add-on package (which needs bpy),
    # the same isolation test_bake_queue uses for a module with imports.
    logging_stub = types.ModuleType("open_painter.utils.logging")
    logging_stub.logger = logging.getLogger("open_painter.devices_test")
    with patch.dict(sys.modules, {
        "open_painter": types.ModuleType("open_painter"),
        "open_painter.baking": types.ModuleType("open_painter.baking"),
        "open_painter.utils": types.ModuleType("open_painter.utils"),
        "open_painter.utils.logging": logging_stub,
    }):
        spec = importlib.util.spec_from_file_location(
            "open_painter.baking.devices_test", ROOT / "src/open_painter/baking/devices.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


devices = load_devices()


class Preferences:
    """A CyclesPreferences stand-in; enumeration is opt-in and counted."""

    def __init__(self, backend, saved=(), count=None):
        self.compute_device_type = backend
        self.devices = [SimpleNamespace(type=kind, use=use) for kind, use in saved]
        self.count = count
        self.enumerations = 0

    def get_num_gpu_devices(self):
        self.enumerations += 1
        if self.count is None:
            raise AssertionError("device enumeration must not run for a saved device list")
        return self.count


def scene(device):
    return SimpleNamespace(cycles=SimpleNamespace(device=device))


class GpuAvailableTests(unittest.TestCase):
    def setUp(self):
        devices._PROBES.clear()

    def live(self, preferences):
        return patch.object(devices, "_cycles_preferences", return_value=preferences)

    def test_enabled_saved_device_answers_without_enumerating(self):
        preferences = Preferences("OPTIX", [("OPTIX", True)])
        with self.live(preferences):
            self.assertTrue(devices.gpu_available())
        self.assertEqual(preferences.enumerations, 0)

    def test_disabled_devices_stay_disabled(self):
        preferences = Preferences("CUDA", [("CUDA", False), ("CUDA", False)])
        with self.live(preferences):
            self.assertFalse(devices.gpu_available())
        self.assertEqual(preferences.enumerations, 0)

    def test_non_gpu_backend_is_cpu(self):
        preferences = Preferences("NONE", [("CUDA", True)])
        with self.live(preferences):
            self.assertFalse(devices.gpu_available())
        self.assertEqual(preferences.enumerations, 0)

    def test_missing_cycles_preferences_is_cpu(self):
        with patch.object(devices, "_cycles_preferences", return_value=None):
            self.assertFalse(devices.gpu_available())

    def test_empty_device_list_probes_once_and_caches(self):
        preferences = Preferences("CUDA", (), count=2)
        with self.live(preferences):
            self.assertTrue(devices.gpu_available())
            self.assertTrue(devices.gpu_available())
        self.assertEqual(preferences.enumerations, 1)

    def test_failed_enumeration_answers_cpu(self):
        preferences = Preferences("ONEAPI", ())
        with self.live(preferences), self.assertLogs("open_painter.devices_test", level="WARNING") as logs:
            self.assertFalse(devices.gpu_available())
        self.assertTrue(any("Cycles GPU query failed" in line for line in logs.output))

    def test_resolve_prefers_gpu_for_auto_when_available(self):
        preferences = Preferences("OPTIX", [("OPTIX", True)])
        with self.live(preferences):
            self.assertEqual(devices.resolve(scene("CPU"), devices.AUTO), ("GPU", None))
            self.assertEqual(devices.resolve(scene("GPU"), devices.SCENE), ("GPU", None))
            self.assertEqual(devices.resolve(scene("CPU"), devices.SCENE), ("CPU", None))

    def test_resolve_cpu_never_reads_devices(self):
        preferences = Preferences("OPTIX", [("OPTIX", True)])
        with self.live(preferences):
            self.assertEqual(devices.resolve(scene("GPU"), devices.CPU), ("CPU", None))
        self.assertEqual(preferences.enumerations, 0)

    def test_resolve_reports_scene_gpu_fallback(self):
        preferences = Preferences("CUDA", [("CUDA", False)])
        with self.live(preferences):
            device, note = devices.resolve(scene("GPU"), devices.SCENE)
        self.assertEqual(device, "CPU")
        self.assertTrue(note)

    def test_resolve_auto_stays_quiet_without_gpu(self):
        preferences = Preferences("NONE")
        with self.live(preferences):
            device, note = devices.resolve(scene("GPU"), devices.AUTO)
        self.assertEqual(device, "CPU")
        self.assertIsNone(note)


class SmallArraysTests(unittest.TestCase):
    """Cycles reads its growth switch while a bake runs; afterwards nothing of it is left."""

    def test_cycles_may_not_grow_during_a_bake(self):
        with patch.dict(os.environ):
            os.environ.pop(devices.METAL_GROWTH, None)
            with devices.small_arrays():
                self.assertEqual(os.environ[devices.METAL_GROWTH], "0")
            self.assertNotIn(devices.METAL_GROWTH, os.environ)

    def test_a_failed_bake_leaves_nothing_behind(self):
        with patch.dict(os.environ):
            os.environ.pop(devices.METAL_GROWTH, None)
            with self.assertRaises(RuntimeError), devices.small_arrays():
                raise RuntimeError("Cycles failed")
            self.assertNotIn(devices.METAL_GROWTH, os.environ)

    def test_the_artists_own_value_stays(self):
        with patch.dict(os.environ, {devices.METAL_GROWTH: "50"}):
            with devices.small_arrays():
                self.assertEqual(os.environ[devices.METAL_GROWTH], "50")
            self.assertEqual(os.environ[devices.METAL_GROWTH], "50")


class HeavyTests(unittest.TestCase):
    """Auto sends a part to the GPU only when its bake session pays for starting one."""

    def test_one_small_part_of_many_stays_on_the_cpu(self):
        # One of 43 parts sharing a 1024 atlas, at the default 16 samples, on 11 threads.
        self.assertFalse(devices.heavy(17_000, 16, 11))
        self.assertFalse(devices.heavy(17_000, 16, 11, bevel=12))

    def test_a_part_filling_the_atlas_goes_to_the_gpu(self):
        self.assertTrue(devices.heavy(0.69 * 1024 * 1024, 16, 11))
        self.assertTrue(devices.heavy(0.69 * 512 * 512, 16, 11, bevel=12))

    def test_the_bar_is_half_a_second_of_cpu_time(self):
        bar = devices.GPU_SECONDS * devices.THREAD_RATE
        self.assertEqual(bar, 250_000)
        self.assertFalse(devices.heavy(bar - 1, 1, 1))
        self.assertTrue(devices.heavy(bar, 1, 1))
        # Samples multiply the work; threads divide it.
        self.assertTrue(devices.heavy(bar / 16, 16, 1))
        self.assertFalse(devices.heavy(bar, 1, 2))
        self.assertTrue(devices.heavy(bar * 2, 1, 2))

    def test_a_machine_that_reports_no_threads_counts_as_one(self):
        self.assertTrue(devices.heavy(250_000, 1, 0))

    def test_each_bevel_ray_weighs_a_third_of_a_sample(self):
        # 100 thousand texels at 16 samples: 1.6 million, under the 2 million of 8 threads.
        self.assertFalse(devices.heavy(100_000, 16, 8))
        self.assertFalse(devices.heavy(100_000, 16, 8, bevel=3))    # three rays: one sample's worth
        self.assertTrue(devices.heavy(100_000, 16, 8, bevel=12))    # the curvature set: four
        self.assertTrue(devices.heavy(100_000, 16, 8, bevel=4))     # 2.13 million
        # A Bevel node never makes a bake lighter than its plain pass.
        self.assertTrue(devices.heavy(125_000, 16, 8, bevel=2))


if __name__ == "__main__":
    unittest.main()
