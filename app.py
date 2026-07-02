import io
import threading

import torch
from fastapi import FastAPI, Form, UploadFile, File
from fastapi.responses import Response
from PIL import Image

app = FastAPI()

# ---- config --------------------------------------------------------------

USE_SDXL = False

SDXL_BASE = "stabilityai/stable-diffusion-xl-base-1.0"
PIXEL_LORA_REPO = "nerijs/pixel-art-xl"
PIXEL_LORA_FILE = "pixel-art-xl.safetensors"
PIXEL_LORA_TRIGGER = "pixel"
LCM_LORA_REPO = "latent-consistency/lcm-lora-sdxl"

SD15_MODEL_ID = "runwayml/stable-diffusion-v1-5"  # fallback if USE_SDXL = False

DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
DTYPE = torch.float16 if DEVICE == "cuda" else torch.float32

# ---- lazy model loading -----------------------------------------------

_txt2img_pipe = None
_img2img_pipe = None
_animate_pipe = None
_lock = threading.Lock()


def _apply_low_vram(pipe):
    if DEVICE == "cuda":
        pipe.enable_model_cpu_offload()
        pipe.enable_vae_slicing()
        pipe.enable_attention_slicing()
    return pipe


def get_txt2img_pipe():
    global _txt2img_pipe
    with _lock:
        if _txt2img_pipe is None:
            if USE_SDXL:
                from diffusers import StableDiffusionXLPipeline, LCMScheduler
                pipe = StableDiffusionXLPipeline.from_pretrained(
                    SDXL_BASE, torch_dtype=DTYPE, variant="fp16" if DEVICE == "cuda" else None
                )
                pipe.scheduler = LCMScheduler.from_config(pipe.scheduler.config)
                pipe.load_lora_weights(LCM_LORA_REPO, adapter_name="lcm")
                pipe.load_lora_weights(PIXEL_LORA_REPO, weight_name=PIXEL_LORA_FILE, adapter_name="pixel")
                pipe.set_adapters(["lcm", "pixel"], adapter_weights=[1.0, 1.2])
                _txt2img_pipe = _apply_low_vram(pipe)
            else:
                from diffusers import AutoPipelineForText2Image, LCMScheduler
                pipe = AutoPipelineForText2Image.from_pretrained(
                    SD15_MODEL_ID,
                    torch_dtype=DTYPE,
                    safety_checker=None,
                    variant="fp16" if DEVICE == "cuda" else None
                )
                pipe.scheduler = LCMScheduler.from_config(pipe.scheduler.config)
                pipe.load_lora_weights("latent-consistency/lcm-lora-sdv1-5", adapter_name="lcm")
                pipe.load_lora_weights("artificialguybr/pixelartredmond-1-5v-pixel-art-loras-for-sd-1-5", weight_name="PixelArtRedmond15V-PixelArt-PIXARFK.safetensors", adapter_name="pixel")
                pipe.set_adapters(["lcm", "pixel"], adapter_weights=[1.0, 1.0])
                _txt2img_pipe = _apply_low_vram(pipe) if DEVICE == "cuda" else pipe.to(DEVICE)
    return _txt2img_pipe


def get_img2img_pipe():
    global _img2img_pipe
    with _lock:
        if _img2img_pipe is None:
            if USE_SDXL:
                from diffusers import StableDiffusionXLImg2ImgPipeline, LCMScheduler
                pipe = StableDiffusionXLImg2ImgPipeline.from_pretrained(
                    SDXL_BASE, torch_dtype=DTYPE, variant="fp16" if DEVICE == "cuda" else None
                )
                pipe.scheduler = LCMScheduler.from_config(pipe.scheduler.config)
                pipe.load_lora_weights(LCM_LORA_REPO, adapter_name="lcm")
                pipe.load_lora_weights(PIXEL_LORA_REPO, weight_name=PIXEL_LORA_FILE, adapter_name="pixel")
                pipe.set_adapters(["lcm", "pixel"], adapter_weights=[1.0, 1.2])
                _img2img_pipe = _apply_low_vram(pipe)
            else:
                from diffusers import AutoPipelineForImage2Image, LCMScheduler
                pipe = AutoPipelineForImage2Image.from_pretrained(
                    SD15_MODEL_ID,
                    torch_dtype=DTYPE,
                    safety_checker=None,
                    variant="fp16" if DEVICE == "cuda" else None
                )
                pipe.scheduler = LCMScheduler.from_config(pipe.scheduler.config)
                pipe.load_lora_weights("latent-consistency/lcm-lora-sdv1-5", adapter_name="lcm")
                pipe.load_lora_weights("artificialguybr/pixelartredmond-1-5v-pixel-art-loras-for-sd-1-5", weight_name="PixelArtRedmond15V-PixelArt-PIXARFK.safetensors", adapter_name="pixel")
                pipe.set_adapters(["lcm", "pixel"], adapter_weights=[1.0, 1.0])
                _img2img_pipe = _apply_low_vram(pipe) if DEVICE == "cuda" else pipe.to(DEVICE)
    return _img2img_pipe


def get_animate_pipe():
    global _animate_pipe
    with _lock:
        if _animate_pipe is None:
            from diffusers import AnimateDiffVideoToVideoPipeline, MotionAdapter, DDIMScheduler
            adapter = MotionAdapter.from_pretrained("guoyww/animatediff-motion-adapter-v1-5-2", torch_dtype=DTYPE)
            pipe = AnimateDiffVideoToVideoPipeline.from_pretrained(
                SD15_MODEL_ID,
                motion_adapter=adapter,
                torch_dtype=DTYPE,
                variant="fp16" if DEVICE == "cuda" else None,
                safety_checker=None
            )
            pipe.scheduler = DDIMScheduler.from_config(
                pipe.scheduler.config, 
                clip_sample=False, 
                timestep_spacing="linspace", 
                beta_schedule="linear", 
                steps_offset=1
            )
            
            pipe.load_lora_weights("artificialguybr/pixelartredmond-1-5v-pixel-art-loras-for-sd-1-5", weight_name="PixelArtRedmond15V-PixelArt-PIXARFK.safetensors", adapter_name="pixel")
            pipe.set_adapters(["pixel"], adapter_weights=[1.0])
            
            _animate_pipe = _apply_low_vram(pipe) if DEVICE == "cuda" else pipe.to(DEVICE)
    return _animate_pipe


# ---- pixel-art post-processing -----------------------------------------

def pixelate(img: Image.Image, pixel_size: int, colors: int, dither: bool = False) -> Image.Image:
    img = img.convert("RGB")
    if pixel_size > 1:
        w, h = img.size
        small = img.resize((max(1, w // pixel_size), max(1, h // pixel_size)), Image.BOX)
        img = small
    if colors and colors > 1:
        dither_mode = Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE
        img = img.quantize(colors=colors, method=Image.MEDIANCUT, dither=dither_mode).convert("RGB")
    return img

def load_image_with_bg(file_bytes: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(file_bytes))
    if img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info):
        img = img.convert("RGBA")
        bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
        bg.paste(img, (0, 0), img)
        return bg.convert("RGB")
    return img.convert("RGB")


def png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def seed_generator(seed: int):
    if seed is None or seed < 0:
        return None
    g = torch.Generator(device=DEVICE)
    g.manual_seed(seed)
    return g


# ---- routes --------------------------------------------------------------

@app.get("/health")
def health():
    return {"status": "ok", "device": DEVICE}


@app.post("/generate")
def generate(
    prompt: str = Form(...),
    negative_prompt: str = Form(""),
    width: int = Form(128),
    height: int = Form(128),
    steps: int = Form(8),
    guidance_scale: float = Form(1.5),
    seed: int = Form(-1),
    pixel_size: int = Form(1),
    colors: int = Form(0),
    dither: int = Form(0),
):
    pipe = get_txt2img_pipe()
    if USE_SDXL:
        if PIXEL_LORA_TRIGGER not in prompt.lower():
            prompt = f"{PIXEL_LORA_TRIGGER}, {prompt}"
    else:
        if "pixel" not in prompt.lower():
            prompt = f"Pixel Art, PixArFK, {prompt}"
    min_gen = 768 if USE_SDXL else 512
    gen_w = max(min_gen, width * max(pixel_size, 1))
    gen_h = max(min_gen, height * max(pixel_size, 1))
    gen_w -= gen_w % 8
    gen_h -= gen_h % 8

    result = pipe(
        prompt=prompt,
        negative_prompt=negative_prompt or None,
        width=gen_w,
        height=gen_h,
        num_inference_steps=steps,
        guidance_scale=guidance_scale,
        generator=seed_generator(seed),
    ).images[0]

    result = result.resize((width, height), Image.BOX)
    out = pixelate(result, pixel_size, colors, dither=bool(dither))
    return Response(content=png_bytes(out), media_type="image/png")


@app.post("/img2img")
def img2img(
    prompt: str = Form(...),
    negative_prompt: str = Form(""),
    strength: float = Form(0.6),
    steps: int = Form(8),
    guidance_scale: float = Form(1.5),
    seed: int = Form(-1),
    pixel_size: int = Form(1),
    colors: int = Form(0),
    dither: int = Form(0),
    image: UploadFile = File(...),
):
    pipe = get_img2img_pipe()
    if USE_SDXL:
        if PIXEL_LORA_TRIGGER not in prompt.lower():
            prompt = f"{PIXEL_LORA_TRIGGER}, {prompt}"
    else:
        if "pixel" not in prompt.lower():
            prompt = f"Pixel Art, PixArFK, {prompt}"

    init_image = load_image_with_bg(image.file.read())
    w, h = init_image.size

    if USE_SDXL:
        scale = max(1, 768 // max(w, h) + 1)
        gen_image = init_image.resize((w * scale, h * scale), Image.NEAREST)
    else:
        scale = max(1, 512 // max(w, h) + 1)
        gen_image = init_image.resize((w * scale, h * scale), Image.NEAREST)

    result = pipe(
        prompt=prompt,
        negative_prompt=negative_prompt or None,
        image=gen_image,
        strength=strength,
        num_inference_steps=steps,
        guidance_scale=guidance_scale,
        generator=seed_generator(seed),
    ).images[0]

    result = result.resize((w, h), Image.BOX)
    out = pixelate(result, pixel_size, colors, dither=bool(dither))
    return Response(content=png_bytes(out), media_type="image/png")


@app.post("/animate")
def animate(
    prompt: str = Form(...),
    negative_prompt: str = Form(""),
    strength: float = Form(0.8),
    steps: int = Form(25),
    guidance_scale: float = Form(7.5),
    seed: int = Form(-1),
    pixel_size: int = Form(1),
    colors: int = Form(0),
    dither: int = Form(0),
    frames: int = Form(8),
    image: UploadFile = File(...),
):
    pipe = get_animate_pipe()
    if "pixel" not in prompt.lower():
        prompt = f"Pixel Art, PixArFK, {prompt}"
        
    init_image = load_image_with_bg(image.file.read())
    w, h = init_image.size

    scale = max(1, 512 // max(w, h) + 1)
    gen_w, gen_h = w * scale, h * scale
    gen_w -= gen_w % 8
    gen_h -= gen_h % 8
    gen_image = init_image.resize((gen_w, gen_h), Image.NEAREST)

    video = [gen_image] * frames

    result_frames = pipe(
        video=video,
        prompt=prompt,
        negative_prompt=negative_prompt or None,
        strength=strength,
        num_inference_steps=steps,
        guidance_scale=guidance_scale,
        generator=seed_generator(seed),
    ).frames[0]

    sheet = Image.new('RGB', (w * frames, h))
    for i, frame in enumerate(result_frames):
        frame = frame.resize((w, h), Image.BOX)
        sheet.paste(frame, (i * w, 0))

    out = pixelate(sheet, pixel_size, colors, dither=bool(dither))
    return Response(content=png_bytes(out), media_type="image/png")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
