"""Tests of the base, without Qt. From an app's folder:

    python -m unittest discover -s appcore/tests -t .

(or from the base's repository alone: python -m unittest discover -s tests -t ..)
"""

from __future__ import annotations

import importlib
import importlib.util
import random
import runpy
import subprocess
import sys
import tempfile
import types
import unittest
from array import array
from pathlib import Path

CORE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE.parent))

from appcore import app, guitar_synth, i18n  # noqa: E402
from appcore import music_theory as mt  # noqa: E402


def _tool(name: str):
    spec = importlib.util.spec_from_file_location(name, CORE / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    old = sys.argv
    sys.argv = [name, "--core"]
    try:
        spec.loader.exec_module(module)
    finally:
        sys.argv = old
    return module


class AppConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self._saved = app._info

    def tearDown(self) -> None:
        app._info = self._saved

    def test_defaults_without_app_info(self) -> None:
        app._info = types.ModuleType("app_info")
        self.assertEqual(app.name(), "App")
        self.assertEqual(app.languages()[0], "en")
        self.assertEqual(app.get("VOICES"), ("steel", "nylon"))

    def test_values_and_slug(self) -> None:
        info = types.ModuleType("app_info")
        info.NAME = "Riff_Finder2"
        info.LANGUAGES = ("fr", "en")
        app._info = info
        self.assertEqual(app.slug(), "rifffinder2")
        self.assertEqual(app.languages(), ("en", "fr"))
        self.assertFalse(app.portrait())                    # default: landscape
        self.assertEqual(app.home_page(), 0)
        info.ORIENTATION, info.HOME_PAGE = "portrait", 2
        self.assertTrue(app.portrait())
        self.assertEqual(app.home_page(), 2)
        self.assertEqual(app.phone_size(), (390, 844))
        pages = [("A", "play", None), ("B", "chords", None)]
        self.assertEqual(app.home_page(pages), 1)           # 2, kept inside the list
        info.HOME_PAGE = "chords"                           # by its icon's name
        self.assertEqual(app.home_page(pages), 1)
        info.HOME_PAGE = "missing"
        self.assertEqual(app.home_page(pages), 0)

    def test_android_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "app_info.py").write_text('NAME = "MyApp"\nANDROID_PERMISSIONS = ("RECORD_AUDIO",)\n',
                                                encoding="utf-8")
            out = subprocess.run([sys.executable, str(CORE / "android" / "app_config.py"), tmp],
                                 capture_output=True, text=True, check=True).stdout
            values = dict(line.removeprefix("export ").split("=", 1) for line in out.splitlines())
            self.assertEqual(values["APP_PACKAGE"], "com.myapp.app")
            self.assertEqual(values["JAVA_PACKAGE"], "org.myapp")
            self.assertEqual(values["APP_KEY_ALIAS"], "myapp")
            self.assertIn("android.permission.RECORD_AUDIO", values["APP_PERMISSIONS"])
            self.assertEqual(values["APP_ORIENTATION"], "landscape")       # default
            Path(tmp, "app_info.py").write_text('NAME = "MyApp"\nORIENTATION = "portrait"\n',
                                                encoding="utf-8")
            out = subprocess.run([sys.executable, str(CORE / "android" / "app_config.py"), tmp],
                                 capture_output=True, text=True, check=True).stdout
            self.assertIn("export APP_ORIENTATION=portrait", out.splitlines())
            self.assertNotIn("billing", out)                               # no Pro version
            Path(tmp, "app_info.py").write_text(
                'NAME = "MyApp"\nPRO_PRODUCT = "pro"\n'
                'GRADLE_DEPENDENCIES = ("com.android.billingclient:billing:9.0.0",)\n'
                'LIBRARY_PERMISSIONS = ("WAKE_LOCK",)\n', encoding="utf-8")
            out = subprocess.run([sys.executable, str(CORE / "android" / "app_config.py"), tmp],
                                 capture_output=True, text=True, check=True).stdout
            values = dict(line.removeprefix("export ").split("=", 1) for line in out.splitlines())
            self.assertEqual(values["APP_PRO_PRODUCT"], "pro")
            deps = values["APP_GRADLE_DEPS"].split(",")
            self.assertEqual(deps[0], "com.android.billingclient:billing:9.0.0")   # the app's
            self.assertEqual(sum("billingclient" in d for d in deps), 1)
            self.assertIn("com.android.vending.BILLING", values["APP_LIBRARY_PERMISSIONS"])
            self.assertIn("android.permission.WAKE_LOCK", values["APP_LIBRARY_PERMISSIONS"])
            Path(tmp, "app_info.py").write_text('NAME = "My App"\n', encoding="utf-8")
            bad = subprocess.run([sys.executable, str(CORE / "android" / "app_config.py"), tmp],
                                 capture_output=True, text=True)
            self.assertNotEqual(bad.returncode, 0)


class ProTests(unittest.TestCase):
    """Pro version (pro.py) and the file bridge with Java (bridge.py), without Qt."""

    def setUp(self) -> None:
        self._saved = app._info
        info = types.ModuleType("app_info")
        info.NAME = "RiffFinder"
        app._info = info

    def tearDown(self) -> None:
        app._info = self._saved

    def test_without_pro_version(self) -> None:
        from appcore import pro
        self.assertFalse(pro.enabled())
        self.assertTrue(pro.is_pro())           # everything open
        self.assertFalse(pro.code_enabled())
        self.assertFalse(pro.redeem("RIFF-AAAA-BBBB-CCCC"))

    def test_code(self) -> None:
        import hashlib
        import os

        from appcore import pro
        app._info.PRO_PRODUCT = "pro"
        self.assertTrue(pro.enabled())
        self.assertEqual(pro.normalize_code(" riff-ab12 cd "), "RIFFAB12CD")
        # same fingerprint as before the base had it: the codes given stay valid
        old = hashlib.sha256(("RiffFinder unlock code\n" + "RIFFAB12CD").encode()).hexdigest()
        self.assertEqual(pro.code_hash("riff-ab12-cd"), old)
        self.assertFalse(pro.code_enabled())    # no UNLOCK_CODE_SHA256
        app._info.UNLOCK_CODE_SHA256 = old
        self.assertTrue(pro.code_enabled())
        saved = os.environ.get("RIFFFINDER_PRO")
        try:
            os.environ["RIFFFINDER_PRO"] = "1"
            self.assertTrue(pro.is_pro())
            os.environ["RIFFFINDER_PRO"] = "0"
            self.assertFalse(pro.is_pro())
        finally:
            os.environ.pop("RIFFFINDER_PRO", None)
            if saved is not None:
                os.environ["RIFFFINDER_PRO"] = saved
        tool = _tool("unlock_code")
        self.assertTrue(tool.new_code().startswith("RIFF-"))
        app._info.UNLOCK_CODE_PREFIX = "pitch"
        self.assertTrue(tool.new_code().startswith("PITCH-"))

    def test_bridge_files(self) -> None:
        import os

        from appcore import bridge
        old = os.environ.pop("ANDROID_PRIVATE", None)
        try:
            self.assertFalse(bridge.available())
            self.assertFalse(bridge.request("billing:buy"))
            self.assertEqual(bridge.state(), {})
            with tempfile.TemporaryDirectory() as folder:
                os.environ["ANDROID_PRIVATE"] = folder
                self.assertTrue(bridge.request("billing:buy"))
                self.assertTrue(bridge.request("reminder:update"))
                names = sorted(p.name for p in (Path(folder) / "bridge").iterdir())
                self.assertEqual(len(names), 2)
                self.assertTrue(all(n.startswith("request-") and n.endswith(".txt")
                                    for n in names))
                first = (Path(folder) / "bridge" / names[0]).read_text(encoding="utf-8")
                self.assertEqual(first, "billing:buy")       # in the order of the requests
                (Path(folder) / "bridge" / "state.json").write_text(
                    '{"billing": {"pro": true, "price": "€4.99"}}', encoding="utf-8")
                self.assertTrue(bridge.state()["billing"]["pro"])
                self.assertTrue(bridge.write_json("reminder.json", {"hour": 19}))
                self.assertEqual(bridge.read_json("reminder.json"), {"hour": 19})
        finally:
            os.environ.pop("ANDROID_PRIVATE", None)
            if old is not None:
                os.environ["ANDROID_PRIVATE"] = old

    def test_java_templates(self) -> None:
        """Without a Pro version, build_apk.sh removes the @PRO@ lines: what is
        left of Bridge.java must not mention PlayBilling."""
        text = (CORE / "android" / "java" / "Bridge.java.in").read_text(encoding="utf-8")
        kept = [line for line in text.splitlines() if "@PRO@" not in line]
        self.assertFalse([line for line in kept if "PlayBilling" in line
                          and not line.lstrip().startswith(("*", "//"))])
        self.assertIn("AppHooks.onCommand", text)
        hooks = (CORE / "android" / "java" / "AppHooks.java.in").read_text(encoding="utf-8")
        self.assertIn("static boolean onCommand", hooks)


class P4aHookTests(unittest.TestCase):
    """The app's own Android resources and manifest entries (p4a_hook.py)."""

    def test_app_android_added_once(self) -> None:
        import runpy
        add = runpy.run_path(str(CORE / "android" / "p4a_hook.py"))["add_app_android"]
        with tempfile.TemporaryDirectory() as folder:
            dist, source = Path(folder) / "dist", Path(folder) / "app"
            manifest = dist / "src" / "main" / "AndroidManifest.xml"
            manifest.parent.mkdir(parents=True)
            source.mkdir()
            manifest.write_text("<manifest><application></application></manifest>",
                                encoding="utf-8")
            self.assertEqual(add(dist, source), [])      # an app without any
            (source / "res" / "xml").mkdir(parents=True)
            (source / "res" / "xml" / "widget.xml").write_text("<a/>", encoding="utf-8")
            (source / "application.xml").write_text("<receiver/>", encoding="utf-8")
            for _ in range(2):
                add(dist, source)
            self.assertEqual(manifest.read_text(encoding="utf-8"),
                             "<manifest><application><receiver/></application></manifest>")
            self.assertTrue((dist / "src/main/res/xml/widget.xml").is_file())


class TranslationTests(unittest.TestCase):
    def test_every_core_text_is_translated(self) -> None:
        check = _tool("i18n_check")
        texts = check.core_texts()
        self.assertGreater(len(texts), 50)
        for code in i18n.ALL_LANGUAGES:
            if code == "en":
                continue
            catalog = importlib.import_module(f"appcore.locales.{code}").T
            missing, _, wrong = check.check(catalog, texts)
            self.assertEqual(missing, [], code)
            self.assertEqual(wrong, [], code)

    def test_app_entry_replaces_core_entry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp, "locales")
            pkg.mkdir()
            (pkg / "__init__.py").write_text("", encoding="utf-8")
            (pkg / "fr.py").write_text("T = {'Settings': 'Paramètres', 'Hello': 'Bonjour'}\n",
                                       encoding="utf-8")
            saved = sys.modules.pop("locales", None), sys.modules.pop("locales.fr", None)
            sys.path.insert(0, tmp)
            try:
                catalog = i18n.catalog_for("fr")
                self.assertEqual(catalog["Settings"], "Paramètres")    # the app replaces the base
                self.assertEqual(catalog["Hello"], "Bonjour")
                self.assertEqual(catalog["Error report"], "Rapport d'erreur")   # the base
            finally:
                sys.path.remove(tmp)
                for name in ("locales", "locales.fr"):
                    sys.modules.pop(name, None)
                for name, module in zip(("locales", "locales.fr"), saved):
                    if module is not None:
                        sys.modules[name] = module

    def test_plural_and_fields(self) -> None:
        old = i18n._language, i18n._catalog
        try:
            i18n._language, i18n._catalog = "fr", {"{n} bar": ("{n} mesure", "{n} mesures")}
            self.assertEqual(i18n.ntr("{n} bar", "{n} bars", 0), "0 mesure")
            self.assertEqual(i18n.ntr("{n} bar", "{n} bars", 2), "2 mesures")
            self.assertEqual(i18n.tr("Bar {n}", n=3), "Bar 3")
        finally:
            i18n._language, i18n._catalog = old


class SoundTests(unittest.TestCase):
    def test_voices_have_labels(self) -> None:
        for key in ("steel", "nylon", "keys"):
            self.assertIn(key, guitar_synth.VOICES)

    def test_arpeggio(self) -> None:
        synth = guitar_synth.GuitarSynth(22050, None, "keys")
        perf = guitar_synth.arpeggio(synth, (60, 64, 67), step=0.1, seconds=0.3)
        self.assertEqual(perf.sample_rate, 22050)
        self.assertGreater(len(perf.pcm), 2 * 22050 * 0.5)
        self.assertAlmostEqual(perf.duration, len(perf.pcm) / 2 / 22050, delta=0.01)

    def test_music_theory(self) -> None:
        self.assertEqual(mt.note_pc("A"), 9)
        self.assertIn("Major", mt.CHORDS)


@unittest.skipUnless(sys.byteorder == "little", "arithmetic written for little-endian PCM")
class PcmWithoutAudioopTests(unittest.TestCase):
    """The arithmetic used when audioop is missing (the Android app): forced
    here, so that it is also tested on a computer, and compared with sums done
    sample by sample."""

    def setUp(self) -> None:
        self._saved = guitar_synth.audioop, guitar_synth.FAST, guitar_synth.Mixer.BLOCK
        guitar_synth.audioop, guitar_synth.FAST = None, True
        self.rnd = random.Random(5)

    def tearDown(self) -> None:
        guitar_synth.audioop, guitar_synth.FAST, guitar_synth.Mixer.BLOCK = self._saved

    def _noise(self, count: int, peak: int = 32767) -> bytes:
        edge = (-32768, 32767, 0)   # the extreme values, often
        return array("h", (self.rnd.choice(edge) if self.rnd.random() < 0.05
                           else self.rnd.randint(-peak, peak) for _ in range(count))).tobytes()

    @staticmethod
    def _reference(frames: int, pieces) -> bytes:
        total = [0] * frames
        for offset, pcm in pieces:
            for i, sample in enumerate(array("h", bytes(pcm))):
                total[offset + i] += sample
        return array("h", (max(-32768, min(32767, x)) for x in total)).tobytes()

    def test_mix(self) -> None:
        for frames in (1, 2, 7, 64, 501):
            for _ in range(20):
                pieces = []
                for _ in range(self.rnd.randint(0, 8)):   # loud pieces: the sum clips
                    offset = self.rnd.randrange(frames)
                    pieces.append((offset, self._noise(self.rnd.randint(1, frames - offset))))
                self.assertEqual(guitar_synth.mix(frames, pieces), self._reference(frames, pieces))

    def test_mixer(self) -> None:
        rate = 1000
        for block in (4, 16, 16384):       # small blocks: every sound crosses several
            guitar_synth.Mixer.BLOCK = block
            for seconds in (None, 0.01, 0.3, 1.0):   # None: grows with the sounds
                mixer = guitar_synth.Mixer(rate, seconds)
                pieces = []
                for _ in range(8):
                    pcm, at = self._noise(self.rnd.randint(1, 400)), self.rnd.uniform(-0.1, 1.1)
                    mixer.add(pcm, at)
                    start = int(round(at * rate))
                    if start < 0:
                        pcm, start = pcm[-2 * start:], 0
                    if seconds is not None:
                        pcm = pcm[:2 * max(0, mixer.length - start)]
                    if pcm:
                        pieces.append((start, pcm))
                self.assertEqual(mixer.to_bytes(), self._reference(mixer.length, pieces))
                self.assertEqual(mixer.to_bytes(), mixer.to_bytes())            # asked twice
                longer = mixer.to_bytes(mixer.length / rate + 0.05)             # padded with silence
                self.assertEqual(longer, mixer.to_bytes() + bytes(len(longer) - 2 * mixer.length))

    def test_scale(self) -> None:
        for gain in (0.0, 0.13, 0.27, 0.6, 1.0):
            pcm = self._noise(70001)       # more than one chunk, an odd count
            scaled = array("h", guitar_synth._scale_fast(pcm, gain))
            for before, after in zip(array("h", pcm), scaled):
                self.assertLessEqual(abs(after - before * gain), 1.5)


class TemplateTests(unittest.TestCase):
    def test_new_app(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp, "DemoApp")
            subprocess.run([sys.executable, str(CORE / "tools" / "new_app.py"), "DemoApp", str(dest),
                            "--copy", "--email", "a@b.c"], check=True, capture_output=True)
            info = runpy.run_path(str(dest / "app_info.py"))
            self.assertEqual(info["NAME"], "DemoApp")
            self.assertEqual(info["ANDROID_PACKAGE"], "com.demoapp.app")
            for name in ("main.py", "page_home.py", "page_settings.py", "icons.py", "locales/fr.py",
                         ".github/workflows/android.yml", "appcore/boot.py"):
                self.assertTrue((dest / name).is_file(), name)
            for path in dest.rglob("*.py"):
                if "appcore" in path.parts:
                    continue
                text = path.read_text(encoding="utf-8")
                self.assertNotIn("__APP_NAME__", text, path)
                compile(text, str(path), "exec")
            bad = subprocess.run([sys.executable, str(CORE / "tools" / "new_app.py"), "Demo App",
                                  str(Path(tmp, "x"))], capture_output=True)
            self.assertNotEqual(bad.returncode, 0)


if __name__ == "__main__":
    unittest.main()
