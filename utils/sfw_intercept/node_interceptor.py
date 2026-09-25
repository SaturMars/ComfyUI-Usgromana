# --- START OF FILE utils/node_interceptor.py ---
import torch
import nodes
import numpy as np
from PIL import Image
import latent_preview

from ...utils.media_paths import resolve_output_file_path
from ...utils.sfw_intercept.nsfw_guard import (
    _get_nsfw_pipeline,
    is_sfw_enforced_for_current_session,
    should_block_image_for_current_user,
)
# --- CONFIGURATION ---
SCORE_THRESHOLD = 0.50  

# ----------------------------------------------------------------------------
# PART 1: The Scanner
# ----------------------------------------------------------------------------
def check_tensor_nsfw(images_tensor):
    # 1. CHECK USER PERMISSIONS FIRST
    # Use quiet mode to reduce logging during node execution
    if not is_sfw_enforced_for_current_session(quiet=True):
        # print("[Usgromana] 🛡️ SFW Disabled for this user. Bypassing scan.")
        return False

    # 2. Run Scan
    print("[Usgromana] 🔍 Interceptor: Analysis starting...")
    pipeline = _get_nsfw_pipeline()
    if pipeline is None:
        print("[Usgromana] ⚠️ WARN: Model failed. BLOCKING (Fail-Safe).")
        return True 

    try:
        if images_tensor is None or len(images_tensor) == 0: return False
        
        i = 255. * images_tensor[0].cpu().numpy()
        img = Image.fromarray(np.clip(i, 0, 255).astype(np.uint8))
        
        results = pipeline(img)
        # print(f"[Usgromana] 🔍 Raw Output: {results}")

        if not results: return False
            
        top = results[0]
        label = top.get("label", "").lower()
        score = float(top.get("score", 0.0))
        
        print(f"[Usgromana] 🔍 Decision: Label='{label}' Score={score:.4f}")

        if label == "nsfw" and score > SCORE_THRESHOLD:
            print(f"[Usgromana] 🛑 BLOCKED NSFW (Score {score:.4f})")
            return True
            
    except Exception as e:
        print(f"[Usgromana] ❌ Interceptor Error: {e}")
        return True 
    
    return False


def _tag_saved_image_outputs(result: dict | None) -> None:
    """Write NSFW metadata to disk right after SaveImage, before asset indexing."""
    if not result or not is_sfw_enforced_for_current_session(quiet=True):
        return
    images = (result.get("ui") or {}).get("images") or []
    for img in images:
        if not isinstance(img, dict):
            continue
        path = resolve_output_file_path(
            img.get("filename"),
            (img.get("subfolder") or "").strip() or None,
        )
        if path:
            should_block_image_for_current_user(path, quiet=True, use_cache=True)


# ----------------------------------------------------------------------------
# PART 2: The Latent Preview Guard (per-user)
# ----------------------------------------------------------------------------
class _GuardedPreviewer:
    """Proxy around ComfyUI's real latent previewer.

    Latent previews bypass the node-level NSFW scan, so they must stay
    suppressed for users with SFW enforcement. But the old implementation
    swapped in a global dummy previewer, killing live previews for EVERYONE
    (and it only became visible once the extension actually loaded on
    ComfyUI 0.37). Instead we wrap the real previewer and return None only
    when the user who queued the current prompt has SFW enforcement enabled.

    ComfyUI's sampling callback treats a None preview frame exactly like
    "no previewer", so this can never break sampling.
    """

    def __init__(self, inner):
        self._inner = inner

    def decode_latent_to_preview_image(self, preview_format, x0):
        try:
            if is_sfw_enforced_for_current_session(quiet=True):
                return None
        except Exception:
            # Fail safe: if the policy check explodes, send no preview.
            return None
        return self._inner.decode_latent_to_preview_image(preview_format, x0)

    # Legacy API (older ComfyUI called check_preview + close on previewers)
    def check_preview(self, i, preview_every, total_steps):
        try:
            if is_sfw_enforced_for_current_session(quiet=True):
                return False
        except Exception:
            return False
        inner_check = getattr(self._inner, "check_preview", None)
        if callable(inner_check):
            return inner_check(i, preview_every, total_steps)
        if preview_every == 0:
            return False
        return (i % preview_every) == 0

    def close(self):
        inner_close = getattr(self._inner, "close", None)
        if callable(inner_close):
            inner_close()

    def __getattr__(self, name):
        # Delegate everything else (decode_latent_to_preview, etc.) verbatim.
        return getattr(self._inner, name)


_previewer_guard_installed = False
_original_get_previewer = None


def install_latent_preview_guard():
    """
    Wrap latent_preview.get_previewer so previews are hidden ONLY for users
    with SFW enforcement. Everyone else gets normal ComfyUI live previews.
    Idempotent: safe to call again after a reload.
    """
    global _previewer_guard_installed, _original_get_previewer
    if _previewer_guard_installed:
        return
    _original_get_previewer = latent_preview.get_previewer

    def guarded_get_previewer(device, latent_format):
        real = _original_get_previewer(device, latent_format)
        if real is None:
            return None  # previews disabled server-side (--preview-method none)
        return _GuardedPreviewer(real)

    latent_preview.get_previewer = guarded_get_previewer
    _previewer_guard_installed = True
    print(
        "[Usgromana] 🛡️ Latent preview guard active "
        "(live previews hidden only for SFW-enforced users)."
    )


def disable_latent_previews():
    """Backwards-compatible alias: previews are now gated per user, not killed globally."""
    install_latent_preview_guard()

# ----------------------------------------------------------------------------
# PART 3: The Interceptor (Wrapper)
# ----------------------------------------------------------------------------
_node_interceptor_installed = False


def install_node_interceptor():
    global _node_interceptor_installed
    if _node_interceptor_installed:
        return  # idempotent: never nest NSFW wrappers on re-install
    install_latent_preview_guard()
    print("[Usgromana] 🛡️ Installing Node-Level Image Interceptor...")

    try:
        original_save = nodes.SaveImage.save_images
        original_preview = nodes.PreviewImage.save_images
    except AttributeError:
        return
    _node_interceptor_installed = True

    def intercepted_wrapper(self, images, filename_prefix="ComfyUI", prompt=None, extra_pnginfo=None, mode="unknown"):
        is_bad = check_tensor_nsfw(images)

        if is_bad:
            print(f"[Usgromana] 🛑 BLOCKED {mode}: Replacing with BLACK SQUARE.")
            black_images = torch.zeros_like(images)
            if mode == "save":
                out = original_save(self, black_images, filename_prefix, prompt, extra_pnginfo)
                _tag_saved_image_outputs(out)
                return out
            return original_preview(self, black_images, filename_prefix, prompt, extra_pnginfo)
        
        if mode == "save":
            out = original_save(self, images, filename_prefix, prompt, extra_pnginfo)
            _tag_saved_image_outputs(out)
            return out
        return original_preview(self, images, filename_prefix, prompt, extra_pnginfo)

    def save_patch(self, images, filename_prefix="ComfyUI", prompt=None, extra_pnginfo=None):
        return intercepted_wrapper(self, images, filename_prefix, prompt, extra_pnginfo, mode="save")

    def preview_patch(self, images, filename_prefix="ComfyUI", prompt=None, extra_pnginfo=None):
        return intercepted_wrapper(self, images, filename_prefix, prompt, extra_pnginfo, mode="preview")

    nodes.SaveImage.save_images = save_patch
    nodes.PreviewImage.save_images = preview_patch
    print("[Usgromana] 🛡️ Node Interceptor Active.")
# --- END OF FILE utils/node_interceptor.py ---
