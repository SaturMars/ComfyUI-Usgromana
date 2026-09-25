"""Functional test for the per-user latent preview guard.

Runnable standalone (python tests/test_latent_preview_guard.py) or via pytest.
Stubs every heavy ComfyUI dependency, imports the real node_interceptor module,
and asserts:

1. install_node_interceptor() wraps latent_preview.get_previewer (idempotently)
2. SFW-off users get REAL preview frames (regression: used to be None for all)
3. SFW-enforced users get None (NSFW protection preserved)
4. No-previewer server config still returns None without crashing
5. Legacy check_preview()/close() delegation works
6. SaveImage / PreviewImage still intercepted for NSFW scanning
"""
import importlib.util
import sys
import types
import os

# Windows consoles often default to GBK; the module prints emoji banners.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _root not in sys.path:
    sys.path.insert(0, _root)

PKG = "ComfyUI-Usgromana"
MOD = f"{PKG}.utils.sfw_intercept.node_interceptor"


def _mkmod(name, **attrs):
    m = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(m, k, v)
    sys.modules[name] = m
    return m


# ---- Stub heavy deps before importing the module under test ----
sfw_state = {"enforced": False}
nsfw_calls = {"count": 0}


def _fake_sfw_enforced(quiet=False):
    nsfw_calls["count"] += 1
    return sfw_state["enforced"]


def _fake_should_block(path, quiet=False, use_cache=True):
    return False


# Package hierarchy so the module's `...` relative imports resolve
_pkg = _mkmod(PKG)
_pkg.__path__ = [_root]
_pkg_utils = _mkmod(f"{PKG}.utils")
_pkg_utils.__path__ = [os.path.join(_root, "utils")]
_pkg_sfw = _mkmod(f"{PKG}.utils.sfw_intercept")
_pkg_sfw.__path__ = [os.path.join(_root, "utils", "sfw_intercept")]
# media_paths + nsfw_guard are stubbed (they drag in torch/transformers/etc.)
_mkmod(f"{PKG}.utils.media_paths", resolve_output_file_path=lambda *a, **k: None)
_mkmod(
    f"{PKG}.utils.sfw_intercept.nsfw_guard",
    _get_nsfw_pipeline=lambda: None,
    is_sfw_enforced_for_current_session=_fake_sfw_enforced,
    should_block_image_for_current_user=_fake_should_block,
)

_mkmod("torch", zeros_like=lambda t: t)
_mkmod("numpy", clip=lambda *a, **k: None)
_pil = _mkmod("PIL")
_mkmod("PIL.Image", Image=object)
_pil.Image = sys.modules["PIL.Image"]


class _FakePreviewer:
    """Real-ish previewer: returns JPEG bytes; records close() calls."""

    closed = False

    def decode_latent_to_preview_image(self, preview_format, x0):
        return f"jpeg-bytes-{x0}".encode()

    def decode_latent_to_preview(self, x0):
        return ("fake-latent",)

    def close(self):
        self.closed = True


_latent = _mkmod("latent_preview", get_previewer=lambda device, fmt: _FakePreviewer())

_fake_nodes = _mkmod("nodes")


class _SaveNode:
    def save_images(self, images, filename_prefix="ComfyUI", prompt=None, extra_pnginfo=None):
        return {"ui": {"images": [{"filename": "x.png"}]}, "saved": True}


class _PreviewNode(_SaveNode):
    pass


_fake_nodes.SaveImage = _SaveNode
_fake_nodes.PreviewImage = _PreviewNode
_ORIG_SAVE = _SaveNode.__dict__["save_images"]  # captured BEFORE any install

# ---- Import the real module under test ----
_spec = importlib.util.spec_from_file_location(
    MOD, os.path.join(_root, "utils", "sfw_intercept", "node_interceptor.py")
)
ni = importlib.util.module_from_spec(_spec)
sys.modules[MOD] = ni
_spec.loader.exec_module(ni)

# ---- 1. Guard installed and idempotent ----
ni.install_node_interceptor()
assert callable(_latent.get_previewer), "get_previewer must stay callable"
guard = _latent.get_previewer("cuda", None)
assert guard is not None, "SFW-off user must receive a previewer proxy"
assert not isinstance(guard, _FakePreviewer), "previewer must be wrapped"
assert guard.__class__.__name__ == "_GuardedPreviewer"
_latent.get_previewer("cpu", None)  # second call => idempotent double install check
ni.install_node_interceptor()  # must not re-wrap
guard2 = _latent.get_previewer("cpu", None)
assert guard2.__class__.__name__ == "_GuardedPreviewer", "no nested re-wrap"

# ---- 2. SFW off => real preview bytes flow (THE regression) ----
sfw_state["enforced"] = False
assert guard.decode_latent_to_preview_image("JPEG", 42) == b"jpeg-bytes-42"

# ---- 3. SFW enforced => None (protection preserved) ----
sfw_state["enforced"] = True
assert guard.decode_latent_to_preview_image("JPEG", 42) is None
assert guard.check_preview(4, 2, 10) is False
sfw_state["enforced"] = False
assert guard.check_preview(4, 2, 10) is True, "legacy check_preview delegates"
assert guard.decode_latent_to_preview(7) == ("fake-latent",), "__getattr__ delegation"

# ---- 4. Server has previews disabled => None, no crash ----
_latent.get_previewer = lambda device, fmt: None
ni._previewer_guard_installed = False  # reinstall against new stub
ni.install_latent_preview_guard()
assert _latent.get_previewer("cuda", None) is None

# ---- 5. close() delegates ----
inner = _FakePreviewer()
g = ni._GuardedPreviewer(inner)
g.close()
assert inner.closed is True

# ---- 6. SaveImage/PreviewImage still patched, idempotently ----
sfw_state["enforced"] = False
patched = _fake_nodes.SaveImage.save_images
assert patched is not _ORIG_SAVE, "SaveImage patched"
node = _SaveNode()
res = node.save_images("imgs")
assert res.get("saved") is True
ni.install_node_interceptor()  # second install must not nest wrappers
assert _fake_nodes.SaveImage.save_images is patched, "no double NSFW wrap"

print("ALL PREVIEW GUARD TESTS PASSED")
