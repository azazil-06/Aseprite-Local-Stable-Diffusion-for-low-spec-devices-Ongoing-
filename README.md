# Local Stable Diffusion Aseprite Integration (WIP)

This is an ongoing project to integrate Stable Diffusion with Aseprite to generate pixel art directly in the editor.

## Current Status & Ongoing Work
The integration kinda works, but it's still a work in progress. It runs a local FastAPI server using `diffusers`, processes generation requests, and imports the result into Aseprite using a Lua script. 

Currently, it handles:
- Text -> New Sprite
- Text -> New Layer
- Image -> Image
- Basic Sprite Animation

The main focus right now is improving the pixel-perfect quality and reducing generation times without sacrificing style adherence. I'm tweaking the downscaling and palette quantization.

## Trials & Errors
- **Memory Issues (OOM):** I originally tried running full SDXL. However, with limited VRAM (4GB), it would crash or consume all available disk space for swapping. I added `enable_model_cpu_offload()` and a `USE_SDXL = False` fallback to mitigate this. For now, SD1.5 is the most stable path for lower-end hardware.
- **Pixel Art Style:** Getting "true" pixel art is very hard for diffusion models. Using a LoRA helps, but there's always noise. I implemented nearest-neighbor downscaling and palette quantization in `app.py` to heavily pixelate the output before sending it back to Aseprite. It still requires hand-cleaning, but it's much closer.
- **Asynchronous Execution:** At first, calling the server blocked the entire Aseprite UI. I had to use a detached background process (via bash/bat scripts depending on the OS) and a polling timer in the Lua script to keep the dialog responsive.

## How to run it

### 1. Server setup
Start the local server first. It runs on `http://127.0.0.1:8000`.

```bash
python -m venv .venv
# On Windows:
.venv\Scripts\activate
# On Mac/Linux:
# source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

*Note: The first time you run this, it will download several gigabytes of models.*

### 2. Aseprite setup
1. In Aseprite, go to **File > Scripts > Open Scripts Folder**.
2. Copy `SD_Generate.lua` into that folder.
3. In Aseprite, go to **File > Scripts > Rescan Scripts Folder**.
4. Run the script via **File > Scripts > SD Generate**.


