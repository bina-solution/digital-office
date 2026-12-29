"""The recipes: what a person picks on the screen, and the ComfyUI graph each one is.

A graph is ComfyUI's own API format ({id: {class_type, inputs}}), so the same one runs from the phone's form and opens
in the node editor on a computer. A recipe is here only once it was measured on a plain processor (AGENT.md); what
needs a strong card is in WAITING, by name, and has no button."""
from __future__ import annotations

FAST, FINE = "realesr-general-x4v3.pth", "RealESRGAN_x4plus.pth"
WHITE, STUDIO = 0xFFFFFF, 0xF3F5F7
# BiRefNet looks at the picture at this size. At its own 1024 it needs more than 3 GB on a processor and is killed; at 640
# the edge of the same cup came out clean (AGENT.md, «Measured»). The mask is laid over the picture at its full size.
CLEAN_SIDE = 640

RECIPES = [
    {"id": "clean", "icon": "box", "title": "תמונת מוצר על רקע נקי",
     "text": "מצלמים בטלפון, ומקבלים את המוצר לבדו לקטלוג", "max_side": 1600, "shrink": True, "needs_mb": 2700,
     "options": [{"id": "ground", "title": "רקע", "default": "white",
                  "choices": [["white", "לבן"], ["studio", "אפור בהיר"], ["none", "שקוף"]]}]},
    {"id": "up", "icon": "up", "title": "הגדלה לדפוס",
     "text": "תמונה קטנה גדלה ונשארת חדה", "max_side": 1280, "shrink": False, "needs_mb": 1400,
     "options": [{"id": "scale", "title": "פי כמה", "default": "4", "choices": [["2", "פי 2"], ["4", "פי 4"]]},
                 {"id": "model", "title": "איכות", "default": "fast",
                  "choices": [["fast", "מהיר"], ["fine", "עדין, כמה דקות"]]}]},
]
WAITING = [
    {"icon": "user", "title": "אותה דמות, סצנה אחרת", "text": "עזריה עם אותן פנים בכל פוסט"},
    {"icon": "film", "title": "סרטון קצר מתמונה", "text": "כמה שניות תנועה לרילס"},
    {"icon": "note", "title": "מוזיקה לרילס", "text": "קטע מקורי לפי תיאור"},
]
BY_ID = {r["id"]: r for r in RECIPES}


def choices(recipe: dict, asked: dict) -> dict:
    """The options as this recipe knows them: the default for what was not asked; ValueError for what it does not have."""
    out = {}
    for o in recipe["options"]:
        value = str(asked.get(o["id"]) or o["default"])
        if value not in [c[0] for c in o["choices"]]:
            raise ValueError(f"{o['id']}: {value!r}")
        out[o["id"]] = value
    return out


def graph(rid: str, image: str, width: int, height: int, opts: dict, prefix: str) -> dict:
    """The recipe's graph over an image already in ComfyUI's input folder."""
    def node(kind: str, **inputs) -> dict:
        return {"class_type": kind, "inputs": inputs}

    g = {"1": node("LoadImage", image=image)}
    if rid == "up":
        g["2"] = node("UpscaleModelLoader", model_name=FINE if opts["model"] == "fine" else FAST)
        g["3"] = node("ImageUpscaleWithModel", upscale_model=["2", 0], image=["1", 0])
        last = ["3", 0]
        if opts["scale"] == "2":                    # both models are x4: x2 is x4 brought back by a half
            g["4"] = node("ImageScaleBy", image=last, upscale_method="lanczos", scale_by=0.5)
            last = ["4", 0]
    elif rid == "clean":
        g["2"] = node("LoadBackgroundRemovalModel", bg_removal_name="birefnet.safetensors")
        g["3"] = node("RemoveBackground", bg_removal_model=["2", 0], image=["1", 0], resolution=CLEAN_SIDE)
        if opts["ground"] == "none":
            g["4"] = node("InvertMask", mask=["3", 0])      # JoinImageWithAlpha reads a mask as what is hidden
            g["5"] = node("JoinImageWithAlpha", image=["1", 0], alpha=["4", 0])
        else:
            g["4"] = node("EmptyImage", width=width, height=height, batch_size=1,
                          color=WHITE if opts["ground"] == "white" else STUDIO)
            g["5"] = node("ImageCompositeMasked", destination=["4", 0], source=["1", 0], mask=["3", 0],
                          x=0, y=0, resize_source=False)
        last = ["5", 0]
    else:
        raise KeyError(rid)
    g["9"] = node("SaveImage", images=last, filename_prefix=prefix)
    return g
